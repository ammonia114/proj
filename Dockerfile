FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN groupadd --gid 10001 campus && useradd --uid 10001 --gid campus --no-create-home campus
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY campus ./campus
COPY migrations ./migrations
COPY wsgi.py ./
USER 10001:10001
EXPOSE 8000
CMD ["gunicorn","--bind","0.0.0.0:8000","--worker-class","gthread","--workers","2","--threads","4","--timeout","45","--access-logfile","-","--error-logfile","-","--max-requests","1500","--max-requests-jitter","150","wsgi:app"]
