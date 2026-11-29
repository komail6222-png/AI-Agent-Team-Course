FROM python:3.13-slim@sha256:bf44cdfcb76cd3b41e879bc058fc37ec5872002ccfde7fcb765e218cde0cd79c
# Only the trusted image build uses the network. Generated dependencies are not installed.
RUN pip install --no-cache-dir pytest==9.1.1 iniconfig==2.3.1 packaging==26.3 pluggy==1.6.0 pygments==2.21.0
COPY runner.py /opt/quality/runner.py
COPY preview.py /opt/quality/preview.py
ENV PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
USER 65534:65534
WORKDIR /workspace
