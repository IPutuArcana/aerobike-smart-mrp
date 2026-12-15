FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY aerobike ./aerobike
RUN useradd --create-home planner && mkdir -p /app/var && chown planner /app/var
USER planner
ENTRYPOINT ["python", "-m", "aerobike.cli"]
CMD ["--help"]
