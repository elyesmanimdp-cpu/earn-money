@echo off
rem Earn Money - installation de l'envoi des cours pendant la seance sur le serveur 9 h - 14 h (Windows)
rem A lancer une seule fois, en administrateur, depuis le dossier C:\EarnMoney
set PY=C:\Python38\python.exe
if not exist "%PY%" (
  echo Python 3.8 introuvable dans C:\Python38 : installez-le d'abord.
  pause
  exit /b 1
)
if not exist C:\EarnMoney\cle_seance.txt (
  echo Creez d'abord C:\EarnMoney\cle_seance.txt avec le mot de passe de la seance, sur une seule ligne.
  pause
  exit /b 1
)
schtasks /create /f /tn "EarnMoney seance" /tr "\"%PY%\" C:\EarnMoney\serveur_seance.py" /sc weekly /d MON,TUE,WED,THU,FRI /st 08:55 /ru SYSTEM
echo.
echo Tache "EarnMoney seance" creee : du lundi au vendredi a 8:55, elle s'arrete seule a 14:20.
pause
