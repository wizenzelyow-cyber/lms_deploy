from .settings import *

DEBUG = False

# Dito ilagay yung domain or server IP ng production
ALLOWED_HOSTS = ["mycoopapp.com", "123.45.67.89"]

# Static files (production)
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'

# Security settings (recommended sa production)
SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
