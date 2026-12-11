# SPDX-License-Identifier: MIT
ARG BASE_IMAGE=docker.io/library/ubuntu:24.04
FROM ${BASE_IMAGE} AS windows-helper
RUN apt-get update && apt-get install -y --no-install-recommends gcc-mingw-w64-x86-64-posix && \
    rm -rf /var/lib/apt/lists/*
COPY container/shell_folders.c /tmp/shell_folders.c
RUN x86_64-w64-mingw32-gcc -std=c11 -Wall -Wextra -Werror -Os \
    /tmp/shell_folders.c -lshell32 -lole32 -luuid -o /tmp/shell-folders.exe

FROM ${BASE_IMAGE}
ARG WINE_CHANNEL=staging
ARG WINE_VERSION=
ENV DEBIAN_FRONTEND=noninteractive
RUN dpkg --add-architecture i386 && apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl gnupg && mkdir -p /etc/apt/keyrings
# These are upstream package repositories, not copies of their implementations.
RUN curl -fsSL https://dl.winehq.org/wine-builds/winehq.key -o /etc/apt/keyrings/winehq.asc && \
    curl -fsSL https://packages.mozilla.org/apt/repo-signing-key.gpg -o /etc/apt/keyrings/mozilla.asc && \
    gpg --show-keys --with-colons /etc/apt/keyrings/mozilla.asc | grep -q '^fpr:::::::::35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3:' && \
    printf '%s\n' 'deb [arch=amd64,i386 signed-by=/etc/apt/keyrings/winehq.asc] https://dl.winehq.org/wine-builds/ubuntu/ noble main' > /etc/apt/sources.list.d/winehq.list && \
    printf '%s\n' 'deb [arch=amd64 signed-by=/etc/apt/keyrings/mozilla.asc] https://packages.mozilla.org/apt mozilla main' > /etc/apt/sources.list.d/mozilla.list && \
    printf '%s\n' 'Package: firefox*' 'Pin: origin packages.mozilla.org' 'Pin-Priority: 1001' > /etc/apt/preferences.d/mozilla
RUN case "$WINE_CHANNEL" in stable|staging|devel) ;; *) exit 2 ;; esac && \
    apt-get update && apt-get install -y --install-recommends \
    "winehq-${WINE_CHANNEL}${WINE_VERSION:+=$WINE_VERSION}" \
    firefox dbus dbus-x11 xdg-utils desktop-file-utils libglib2.0-bin \
    python3 python3-xlib tzdata fonts-liberation fonts-dejavu-core mesa-utils vulkan-tools \
    libvulkan1 libvulkan1:i386 && \
    mkdir -p /usr/local/share/cad-capsule && \
    dpkg-query -W -f='${Package}\t${Version}\n' > /usr/local/share/cad-capsule/packages.tsv && \
    rm -rf /var/lib/apt/lists/*
RUN userdel -r ubuntu 2>/dev/null || true
RUN groupadd --gid 1000 capsule && useradd --uid 1000 --gid 1000 --create-home --shell /bin/bash capsule
COPY container/runtime.py /usr/local/lib/cad-capsule/runtime.py
COPY container/window_health.py /usr/local/lib/cad-capsule/window_health.py
COPY container/scripting.py /usr/local/lib/cad-capsule/scripting.py
COPY container/materials.py /usr/local/lib/cad-capsule/materials.py
COPY --from=windows-helper /tmp/shell-folders.exe /usr/local/lib/cad-capsule/shell-folders.exe
COPY container/session.sh /usr/local/bin/capsule-session
COPY container/*.desktop /usr/local/share/applications/
COPY container/new_design_bridge.py /usr/local/share/cad-capsule/addins/CadCapsuleNewDesign.py
COPY LICENSE /usr/local/share/cad-capsule/LICENSE
RUN chmod 755 /usr/local/lib/cad-capsule/runtime.py /usr/local/lib/cad-capsule/scripting.py /usr/local/lib/cad-capsule/materials.py /usr/local/bin/capsule-session && \
    ln -s /usr/local/lib/cad-capsule/scripting.py /usr/local/bin/capsule-python && \
    ln -s /usr/local/lib/cad-capsule/materials.py /usr/local/bin/capsule-materials && \
    ln -s /usr/local/lib/cad-capsule/runtime.py /usr/local/bin/capsule-runtime && \
    ln -s /usr/local/lib/cad-capsule/runtime.py /usr/local/bin/capsule-browser && \
    ln -s /usr/local/lib/cad-capsule/runtime.py /usr/local/bin/capsule-callback && \
    desktop-file-validate /usr/local/share/applications/capsule-*.desktop
ENV HOME=/home/capsule \
    WINEPREFIX=/home/capsule/.local/share/cad-capsule/wineprefix \
    WINEDEBUG=-all \
    XDG_RUNTIME_DIR=/run/user/1000 \
    DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus \
    XDG_CURRENT_DESKTOP=X-Generic \
    GTK_USE_PORTAL=0 \
    MOZ_DBUS_REMOTE=1 \
    GDK_BACKEND=x11 \
    BROWSER=/usr/local/bin/capsule-browser
USER 1000:1000
WORKDIR /home/capsule
ENTRYPOINT ["/usr/local/bin/capsule-session"]
