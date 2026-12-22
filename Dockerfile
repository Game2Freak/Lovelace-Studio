FROM python:3.12-alpine
WORKDIR /app
COPY app.py /app/app.py
CMD ["python", "-u", "/app/app.py"]
