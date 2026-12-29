"""Envoie les vidéos fabriquées par les robots à l'administrateur, en pièces jointes (période d'essai, avant la publication sur Facebook).
Usage : python envoi_email.py "Sujet" fichier1.mp4 [fichier2.mp4 ...]
Secrets : SMTP_USER, SMTP_PASSWORD [, SMTP_HOST] (même boîte que la lettre de clôture). Destinataire : ROBOT_DEST, sinon l'admin."""
import os, sys, ssl, smtplib
from email.message import EmailMessage

DEST = (os.environ.get('ROBOT_DEST') or 'elyes.mani.mdp@gmail.com').strip()


def main():
    if len(sys.argv) < 3:
        sys.exit('Usage : envoi_email.py "Sujet" fichier.mp4 ...')
    sujet, fichiers = sys.argv[1], [f for f in sys.argv[2:] if os.path.isfile(f)]
    if not fichiers:
        print('Aucune vidéo à envoyer.'); return
    user, pwd = os.environ.get('SMTP_USER', '').strip(), os.environ.get('SMTP_PASSWORD', '').strip()
    if not user or not pwd:
        sys.exit('Secrets SMTP_USER / SMTP_PASSWORD absents : envoi impossible.')
    m = EmailMessage()
    m['From'] = f'Earn Money Robot <{user}>'
    m['To'] = DEST
    m['Subject'] = sujet
    noms = '\n'.join('- ' + os.path.basename(f) for f in fichiers)
    m.set_content('Bonjour,\n\nVoici la vidéo fabriquée automatiquement par le robot (essai, rien n\'a été publié) :\n'
                  + noms + '\n\nRegarde-la et dis si elle est bonne avant de brancher la publication sur Facebook et Instagram.\n\nEarn Money Robot')
    for f in fichiers:
        with open(f, 'rb') as h:
            m.add_attachment(h.read(), maintype='video', subtype='mp4', filename=os.path.basename(f))
    host = (os.environ.get('SMTP_HOST') or 'ssl0.ovh.net').strip()
    with smtplib.SMTP_SSL(host, 465, timeout=120, context=ssl.create_default_context()) as srv:
        srv.login(user, pwd)
        srv.send_message(m)
    print('Envoyé à', DEST, ':', ', '.join(os.path.basename(f) for f in fichiers))


if __name__ == '__main__':
    main()
