# LibreOffice Calc plus its Python bridge. LibreOffice opens workbooks only in here. On the host, openpyxl reads their formulas.
FROM debian:trixie-slim
RUN apt-get update -qq \
 && apt-get install -y -qq --no-install-recommends libreoffice-calc python3-uno python3-openpyxl python3-numpy python3-pandas procps unzip >/dev/null \
 && rm -rf /var/lib/apt/lists/* && useradd -u 1000 -M -d /tmp/home agent
# One recorded agent installed this package while working. It is kept here so that the replay needs no network.
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends python3-pip >/dev/null && rm -rf /var/lib/apt/lists/* \
 && pip download -q --no-deps -d /packages numpy-financial==1.0.0
ENV PIP_NO_INDEX=1 PIP_FIND_LINKS=/packages PIP_USER=1 PIP_BREAK_SYSTEM_PACKAGES=1
