import asyncio
import hmac
import json
import logging
import os
import tempfile
import threading
import time
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv
from flask import Flask, flash, redirect, render_template, request, session, url_for
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_wtf import FlaskForm
from wtforms import IntegerField, PasswordField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, NumberRange, Optional

from alerte_bot import extraire_annonces


load_dotenv()
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD")
APP_SECRET_KEY = os.environ.get("APP_SECRET_KEY")
CONFIG_ENCRYPTION_KEY = os.environ.get("CONFIG_ENCRYPTION_KEY")
DATA_DIR = Path(os.environ.get("DATA_DIR", str(Path(__file__).parent / "data")))

if not ADMIN_PASSWORD:
    raise RuntimeError("La variable ADMIN_PASSWORD doit être définie.")
if not APP_SECRET_KEY:
    raise RuntimeError("La variable APP_SECRET_KEY doit être définie.")
if not CONFIG_ENCRYPTION_KEY:
    raise RuntimeError("La variable CONFIG_ENCRYPTION_KEY doit être définie.")

try:
    encryption = Fernet(CONFIG_ENCRYPTION_KEY.encode("ascii"))
except (ValueError, UnicodeEncodeError) as error:
    raise RuntimeError("CONFIG_ENCRYPTION_KEY doit être une clé Fernet valide.") from error

app = Flask(__name__)
app.config.update(
    SECRET_KEY=APP_SECRET_KEY,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "").lower() in {"1", "true", "yes"},
    WTF_CSRF_TIME_LIMIT=3600,
)
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri=os.environ.get("RATELIMIT_STORAGE_URI", "memory://"),
)

SECRET_FIELDS = (
    "VILLE_CIBLES",
    "EMAIL_SENDER",
    "EMAIL_PASSWORD",
    "EMAIL_RECIPIENTS",
    "ADRESSE_PERSONNELLE",
    "USER_ID",
    "USER_PASSWORD",
)
DEFAULT_CONFIGURATION = {
    "VILLE_CIBLES": "",
    "EMAIL_SENDER": "",
    "EMAIL_PASSWORD": "",
    "EMAIL_RECIPIENTS": "",
    "ADRESSE_PERSONNELLE": "",
    "USER_ID": "",
    "USER_PASSWORD": "",
    "CHECK_INTERVAL_MINUTES": 20,
}


class ConfigurationStore:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.RLock()

    def load(self):
        with self.lock:
            if not self.path.exists():
                return DEFAULT_CONFIGURATION.copy()

            try:
                saved = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(saved, dict):
                    raise ValueError("Le fichier de configuration doit contenir un objet JSON.")
                encrypted_secrets = saved.pop("encrypted_secrets")
                if not isinstance(encrypted_secrets, str):
                    raise ValueError("Les paramètres chiffrés sont absents ou invalides.")
                decrypted = json.loads(encryption.decrypt(encrypted_secrets.encode("ascii")))
                if not isinstance(decrypted, dict):
                    raise ValueError("Les paramètres chiffrés doivent contenir un objet JSON.")
            except (
                OSError,
                UnicodeDecodeError,
                json.JSONDecodeError,
                KeyError,
                TypeError,
                ValueError,
                InvalidToken,
            ) as error:
                raise RuntimeError(
                    "Impossible de lire la configuration. Vérifiez le volume et CONFIG_ENCRYPTION_KEY."
                ) from error

            configuration = DEFAULT_CONFIGURATION.copy()
            configuration.update(saved)
            configuration.update(decrypted)
            return configuration

    def save(self, configuration):
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            public_settings = {
                key: value for key, value in configuration.items() if key not in SECRET_FIELDS
            }
            secret_data = {key: configuration[key] for key in SECRET_FIELDS}
            contents = {
                **public_settings,
                "encrypted_secrets": encryption.encrypt(
                    json.dumps(secret_data).encode("utf-8")
                ).decode("ascii"),
            }
            temporary_path = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=self.path.parent, delete=False
                ) as temporary_file:
                    temporary_path = Path(temporary_file.name)
                    temporary_file.write(json.dumps(contents, ensure_ascii=False, indent=2))
                if os.name != "nt":
                    temporary_path.chmod(0o600)
                temporary_path.replace(self.path)
                if os.name != "nt":
                    self.path.chmod(0o600)
            except OSError:
                if temporary_path and temporary_path.exists():
                    temporary_path.unlink()
                raise


store = ConfigurationStore(DATA_DIR / "configuration.json")
state_lock = threading.Lock()
job_lock = threading.Lock()
state = {
    "running": False,
    "last_started": None,
    "last_finished": None,
    "last_error": None,
    "last_result": None,
}


class LoginForm(FlaskForm):
    password = PasswordField("Mot de passe", validators=[DataRequired()])
    submit = SubmitField("Se connecter")


class ConfigurationForm(FlaskForm):
    villes = TextAreaField("Villes à surveiller", validators=[DataRequired()])
    email_sender = StringField("Adresse e-mail d’envoi", validators=[DataRequired()])
    email_password = PasswordField("Mot de passe e-mail", validators=[Optional()])
    email_recipients = TextAreaField("Destinataires (séparés par des virgules)", validators=[DataRequired()])
    address = StringField("Adresse personnelle", validators=[DataRequired()])
    user_id = StringField("Identifiant Complétude", validators=[DataRequired()])
    user_password = PasswordField("Mot de passe Complétude", validators=[Optional()])
    interval = IntegerField(
        "Intervalle de vérification (minutes)",
        validators=[DataRequired(), NumberRange(min=5, max=1440)],
    )
    submit = SubmitField("Enregistrer les paramètres")


class ActionForm(FlaskForm):
    submit = SubmitField()


def authenticated(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("authenticated"):
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def configuration_is_ready(configuration):
    required = (
        "VILLE_CIBLES",
        "EMAIL_SENDER",
        "EMAIL_PASSWORD",
        "EMAIL_RECIPIENTS",
        "ADRESSE_PERSONNELLE",
        "USER_ID",
        "USER_PASSWORD",
    )
    return all(str(configuration.get(key, "")).strip() for key in required)


def run_bot(lock_acquired=False):
    if not lock_acquired and not job_lock.acquire(blocking=False):
        return False

    with state_lock:
        state["running"] = True
        state["last_started"] = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
        state["last_error"] = None
        state["last_result"] = None

    try:
        configuration = store.load()
        if not configuration_is_ready(configuration):
            raise RuntimeError("Complétez et enregistrez les paramètres avant de lancer une vérification.")
        asyncio.run(extraire_annonces(configuration))
        with state_lock:
            state["last_result"] = "La vérification s’est terminée."
        logger.info("Vérification terminée.")
    except Exception as error:
        with state_lock:
            state["last_error"] = str(error)
        logger.exception("Échec de la vérification.")
    finally:
        with state_lock:
            state["running"] = False
            state["last_finished"] = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
        job_lock.release()
    return True


def start_bot():
    if not job_lock.acquire(blocking=False):
        return False
    try:
        threading.Thread(
            target=run_bot,
            kwargs={"lock_acquired": True},
            daemon=True,
            name="bot-check",
        ).start()
    except RuntimeError:
        job_lock.release()
        raise
    return True


def scheduler_loop():
    last_check = time.monotonic()
    while True:
        try:
            interval = int(store.load()["CHECK_INTERVAL_MINUTES"])
            if not 5 <= interval <= 1440:
                raise ValueError("CHECK_INTERVAL_MINUTES doit être compris entre 5 et 1440.")
        except (OSError, RuntimeError, TypeError, ValueError):
            logger.exception("Impossible de lire l’intervalle de vérification.")
            time.sleep(60)
            continue

        if time.monotonic() - last_check >= interval * 60:
            start_bot()
            last_check = time.monotonic()
        else:
            time.sleep(1)


threading.Thread(target=scheduler_loop, daemon=True, name="bot-scheduler").start()


@app.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per minute")
def login():
    form = LoginForm()
    if form.validate_on_submit():
        if form.password.data and hmac.compare_digest(
            form.password.data.encode("utf-8"), ADMIN_PASSWORD.encode("utf-8")
        ):
            session.clear()
            session["authenticated"] = True
            return redirect(url_for("index"))
        flash("Mot de passe incorrect.", "error")
    return render_template("login.html", form=form)


@app.post("/logout")
@authenticated
def logout():
    form = ActionForm()
    if form.validate_on_submit():
        session.clear()
    return redirect(url_for("login"))


@app.route("/", methods=["GET", "POST"])
@authenticated
def index():
    configuration = store.load()
    form = ConfigurationForm()
    if form.validate_on_submit():
        new_configuration = {
            **configuration,
            "VILLE_CIBLES": form.villes.data.strip(),
            "EMAIL_SENDER": form.email_sender.data.strip(),
            "EMAIL_RECIPIENTS": form.email_recipients.data.strip(),
            "ADRESSE_PERSONNELLE": form.address.data.strip(),
            "USER_ID": form.user_id.data.strip(),
            "CHECK_INTERVAL_MINUTES": form.interval.data,
        }
        if form.email_password.data:
            new_configuration["EMAIL_PASSWORD"] = form.email_password.data
        if form.user_password.data:
            new_configuration["USER_PASSWORD"] = form.user_password.data

        if not configuration_is_ready(new_configuration):
            flash("Renseignez les deux mots de passe avant le premier enregistrement.", "error")
        else:
            store.save(new_configuration)
            flash("Paramètres enregistrés.", "success")
            return redirect(url_for("index"))
    elif request.method == "GET":
        form.villes.data = configuration["VILLE_CIBLES"]
        form.email_sender.data = configuration["EMAIL_SENDER"]
        form.email_recipients.data = configuration["EMAIL_RECIPIENTS"]
        form.address.data = configuration["ADRESSE_PERSONNELLE"]
        form.user_id.data = configuration["USER_ID"]
        form.interval.data = configuration["CHECK_INTERVAL_MINUTES"]

    with state_lock:
        current_state = state.copy()
    return render_template(
        "index.html",
        form=form,
        current_state=current_state,
        email_password_configured=bool(configuration["EMAIL_PASSWORD"]),
        user_password_configured=bool(configuration["USER_PASSWORD"]),
        ready=configuration_is_ready(configuration),
        action_form=ActionForm(),
    )


@app.post("/run")
@authenticated
def run_now():
    form = ActionForm()
    if form.validate_on_submit():
        if start_bot():
            flash("Vérification lancée.", "success")
        else:
            flash("Une vérification est déjà en cours.", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
