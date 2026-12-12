"""WSGI config for InvoiceBook."""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "invoiceflow.settings.production")

application = get_wsgi_application()
