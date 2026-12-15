@echo off
rem Earn Money - installation de l'envoi quotidien des cours sur le serveur (Windows)
rem A lancer une seule fois, en administrateur, depuis le dossier C:\EarnMoney
set PY=C:\Python38\python.exe
if not exist "%PY%" (
  echo Python 3.8 introuvable dans C:\Python38 : installez-le d'abord.
  pause
  exit /b 1
)
schtasks /create /f /tn "EarnMoney cours" /tr "\"%PY%\" C:\EarnMoney\serveur.py" /sc weekly /d MON,TUE,WED,THU,FRI /st 16:00 /ru SYSTEM
echo.
echo Tache "EarnMoney cours" creee : du lundi au vendredi a 16:00.
pause
