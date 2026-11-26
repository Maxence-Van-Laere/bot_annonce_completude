import asyncio
from playwright.async_api import async_playwright
import smtplib
from email.mime.text import MIMEText
import os
from dotenv import load_dotenv

load_dotenv()

villes_str = os.environ.get("VILLE_CIBLES", "")
VILLE_CIBLES = [v.strip() for v in villes_str.split(",") if v.strip()]

emails_str = os.environ.get("EMAIL_RECIPIENTS", "")
EMAIL_RECIPIENTS = [e.strip() for e in emails_str.split(",") if e.strip()]

# Configuration
URL = "https://professeur.completude.com/cap"
EMAIL_SENDER = os.environ.get("EMAIL_SENDER")            
EMAIL_PASSWORD = os.environ.get("EMAIL_PASSWORD")           
ADRESSE_PERSONNELLE = os.environ.get("ADRESSE_PERSONNELLE")    

# Identifiants du portail
PORTAIL_URL = "https://professeur.completude.com/cap"
USER_ID = os.environ.get("USER_ID")           
USER_PASSWORD = os.environ.get("USER_PASSWORD")            



async def envoyer_mail(sujet, contenu, configuration):
    msg = MIMEText(contenu, "plain", "utf-8")
    msg["Subject"] = sujet
    msg["From"] = configuration["EMAIL_SENDER"]
    msg["To"] = ", ".join(configuration["EMAIL_RECIPIENTS"])
    
    try:
        with smtplib.SMTP("smtp.gmail.com", 587) as server:
            server.starttls()
            server.login(configuration["EMAIL_SENDER"], configuration["EMAIL_PASSWORD"])
            server.sendmail(
                configuration["EMAIL_SENDER"],
                configuration["EMAIL_RECIPIENTS"],
                msg.as_string(),
            )
    except Exception as e:
        print("Erreur lors de l'envoi du mail :", e)
        raise

async def extraire_annonces(configuration=None):
    #await envoyer_mail("Test", "Ceci est un test")

    if configuration is None:
        configuration = {
            "VILLE_CIBLES": VILLE_CIBLES,
            "EMAIL_SENDER": EMAIL_SENDER,
            "EMAIL_PASSWORD": EMAIL_PASSWORD,
            "EMAIL_RECIPIENTS": EMAIL_RECIPIENTS,
            "ADRESSE_PERSONNELLE": ADRESSE_PERSONNELLE,
            "USER_ID": USER_ID,
            "USER_PASSWORD": USER_PASSWORD,
        }

    villes = configuration["VILLE_CIBLES"]
    if isinstance(villes, str):
        villes = [ville.strip() for ville in villes.split(",") if ville.strip()]

    destinataires = configuration["EMAIL_RECIPIENTS"]
    if isinstance(destinataires, str):
        destinataires = [email.strip() for email in destinataires.split(",") if email.strip()]
    configuration = {**configuration, "VILLE_CIBLES": villes, "EMAIL_RECIPIENTS": destinataires}

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        try:
            page = await browser.new_page()
            await page.goto(PORTAIL_URL)
            print("Page de login chargée")

            await page.fill('input[name="username"]', configuration["USER_ID"])
            await page.fill('input[name="password"]', configuration["USER_PASSWORD"])
            await page.click('button[type="submit"], button:has-text("Se connecter")')
            print("bouton de login cliqué")

            await page.click('div.result-container')
            print("Champ 'Où ?' cliqué")
            await page.click(f'label:has-text("{configuration["ADRESSE_PERSONNELLE"]}")')
            print("Adresse sélectionnée :", configuration["ADRESSE_PERSONNELLE"])
            await page.click('ion-button.submit-button')
            print("Bouton 'Voir les offres' cliqué")

            await asyncio.sleep(3)

            annonces = await page.query_selector_all("div.card")
            print("Nombre d'annonces extraites :", len(annonces))
            print("Villes cibles :", villes)

            for annonce in annonces:
                ville_elem = await annonce.query_selector("div.ville-container h5")
                ville = await ville_elem.inner_text() if ville_elem else ""
                titre_elem = await annonce.query_selector("div.row div.flex-content:nth-child(2) span")
                titre = await titre_elem.inner_text() if titre_elem else ""

                for ville_cible in villes:
                    if ville_cible.lower() in ville.lower():
                        contenu_mail = f"[COMPLETUDE] Annonce à {ville}\n{titre}\n{URL}"
                        await envoyer_mail(f"Nouvelle annonce {ville_cible}", contenu_mail, configuration)
                        print(f"Mail envoyé pour la ville cible '{ville_cible}' :", ville)
        finally:
            await browser.close()

if __name__ == "__main__":
    asyncio.run(extraire_annonces())
