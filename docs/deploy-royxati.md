# Serverga joylash: yakuniy tekshiruv ro'yxati

Avtomatik qismi: `python manage.py check_production` (FAIL bo'lsa joylashmang) va `python manage.py check --deploy`.
Quyidagi qo'lda bajariladigan qismni kod tekshira olmaydi — har bandni o'zingiz belgilab chiqing.

## 1. Server (AWS EC2 yoki boshqa)
- [ ] Security group: faqat 80 va 443 hammaga; 22 (SSH) faqat o'zingizning IP'ingizga.
- [ ] 5432 (Postgres), 6379 (Redis), 8000 (gunicorn), 3310 (clamd) tashqariga OCHIQ EMAS (compose'da `127.0.0.1` ga bog'langan).
- [ ] Elastic IP biriktirilgan, domen A yozuvi shu IP'ga qaragan.
- [ ] SSH faqat kalit bilan, parol bilan kirish o'chiq.
- [ ] IAM: ildiz (root) akkaunt bilan ishlamang; alohida foydalanuvchi, MFA yoqilgan; kalitlar kodda va `.env` da repoga tushmagan.
- [ ] Billing alarm (oylik chegara) qo'yilgan.
- [ ] Ishlatilmayotgan resurslar o'chirilgan: eski EC2, ochiq S3 bucket, bo'sh Elastic IP, eski snapshotlar, sinov bazalari.

## 2. HTTPS
- [ ] `deploy/nginx-https.conf.example` qo'llangan, `certbot` sertifikat olgan, `certbot renew --dry-run` o'tadi.
- [ ] `.env`: `DJANGO_DEBUG=False`, `DJANGO_BEHIND_PROXY=True`, `NUM_PROXIES=1`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS=https://...`.
- [ ] `http://domen` -> `https://domen` ga yo'naltiradi; brauzerda qulf belgisi chiqadi.
- [ ] HSTS: avval `DJANGO_HSTS_SECONDS=3600`; hammasi ishlagach `31536000`. `INCLUDE_SUBDOMAINS`/`PRELOAD` — faqat barcha subdomenlar HTTPS bo'lsa.

## 3. Sirlar
- [ ] `DJANGO_SECRET_KEY` yangi yaratilgan (namunadan emas), `DB_PASSWORD` 12+ belgi, webhook kalitlari 16+ belgi.
- [ ] `.env` fayl ruxsati: `chmod 600 .env`, git'da yo'q (`git ls-files | grep .env` bo'sh).
- [ ] Tarixda sir sizib chiqqan bo'lsa (`git log -p | grep -i password`) — shu sirni almashtiring.

## 4. Zaxira
- [ ] `deploy/crontab.example` o'rnatilgan; zaxira fayllari paydo bo'lyapti.
- [ ] Tiklash kamida bir marta HAQIQATAN sinalgan (`deploy/restore.sh` bo'sh bazaga).
- [ ] Nusxa boshqa joyda ham turadi (S3 yoki boshqa server) — faqat shu EC2 diskida emas. EBS snapshot yoqilgan.

## 5. Ishlash
- [ ] `docker compose up -d`, `docker compose ps` hammasi healthy; `python manage.py migrate` bajarilgan.
- [ ] `check_cache`, `check_antivirus` (yoqilgan bo'lsa), `check_production` — hammasi yaxshi.
- [ ] SMS (Eskiz) haqiqiy raqamga bir marta yuborib sinalgan; `process_outbox` cron'da.
- [ ] Log fayllar hajmi nazoratda (logrotate), `logs/` repoda yo'q.
- [ ] Sinov: ro'yxatdan o'tish -> kirish -> tashkilot yaratish -> fayl yuklash -> CSV eksport.

## 6. Repo tozalash
- [ ] `git rm main python` (ildizdagi bo'sh tasodifiy fayllar).
- [ ] `git ls-files | grep -E "\.env$|\.sql|\.dump|logs/"` bo'sh.
- 