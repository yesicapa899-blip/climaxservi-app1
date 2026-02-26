# CLIMAXSERVI SAS - Cotizaciones / Cuenta de cobro / Facturas (PDF)

## Ejecutar local
1. Instala dependencias:
   pip install -r requirements.txt

2. Ejecuta:
   python app.py

3. Abre:
   http://127.0.0.1:5000/clientes/nuevo
   http://127.0.0.1:5000/documentos/nuevo

## Deploy (recomendado) en Render
- Sube este proyecto a GitHub
- En Render: New -> Web Service -> conecta el repo
- Build command: pip install -r requirements.txt
- Start command: gunicorn app:app

> Nota: Netlify no ejecuta Flask/Python como servidor.
