# Use an official Python base image
FROM python:3.11-slim

# Set working directory
WORKDIR /app

# Install required system packages (if needed)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    ffmpeg && \
    rm -rf /var/lib/apt/lists/*

# Copy requirements and install
COPY requirements.txt .
RUN pip install --upgrade pip && \
    pip install -r requirements.txt && \
    apt-get purge -y build-essential

# Copy project files
COPY . .

RUN mkdir static
# Expose port FastAPI will run on
EXPOSE 8000

# Start FastAPI server
CMD ["uvicorn", "main:app", "--reload", "--host", "0.0.0.0", "--port", "8000"]