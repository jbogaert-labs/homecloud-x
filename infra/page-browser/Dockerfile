# The page browser (plugin websites, docs/websites.md): Chromium with Playwright, amd64 and arm64.
#   docker build -t platform-page-browser:local infra/page-browser
# The Playwright version of the image and of the package must be the same.
FROM mcr.microsoft.com/playwright/python:v1.65.2-noble

RUN pip install --no-cache-dir --break-system-packages playwright==1.65.2

COPY page_browser.py /usr/local/bin/page_browser.py

ENV PAGE_BROWSER_PORT=8650 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp

USER pwuser
EXPOSE 8650
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s CMD python3 -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PAGE_BROWSER_PORT','8650')+'/health',timeout=4)"
CMD ["python3", "-u", "/usr/local/bin/page_browser.py"]
