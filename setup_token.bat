@echo off
title YouTube Live OAuth Token Generator
echo ====================================================
echo   YouTube Live API Refresh Token Generator (Windows)
echo ====================================================
echo.
python -m pip install --quiet google-auth-oauthlib google-api-python-client
python get_youtube_token.py
echo.
pause
