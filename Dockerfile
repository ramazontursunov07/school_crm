FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Oddiy foydalanuvchi: konteyner root bo'lib ishlamasin.
RUN useradd --create-home app && mkdir -p /app/logs /var/lib/school_crm/media \
    && chown -R app /app /var/lib/school_crm
USER app

# collectstatic uchun vaqtinchalik qiymatlar (haqiqiy sirlar imijga yozilmaydi).
RUN DJANGO_SECRET_KEY=build DB_NAME=x DB_USER=x DB_PASSWORD=x \
    python manage.py collectstatic --noinput

EXPOSE 8000
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--timeout", "30"]
