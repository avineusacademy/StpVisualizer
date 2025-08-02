# Use official python slim image
FROM python:3.10-slim

# Set working directory
WORKDIR /app

# Copy requirements and install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

ENV TMPDIR=/tmp

# Copy the app code
RUN mkdir -p /tmp
RUN mkdir -p ./tmp
COPY stp_visualizer.py .

# Expose Streamlit default port
EXPOSE 8501

# Run the app
CMD ["streamlit", "run", "stp_visualizer.py", "--server.port=8501", "--server.enableCORS=false", "--server.headless=true"]
