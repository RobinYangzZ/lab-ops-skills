ARG UBUNTU_IMAGE=ubuntu:24.04
FROM ${UBUNTU_IMAGE}

ARG UBUNTU_MIRROR=http://archive.ubuntu.com/ubuntu
ARG UBUNTU_SECURITY_MIRROR=http://security.ubuntu.com/ubuntu

RUN set -eu; \
    printf 'deb %s noble main universe\n' "$UBUNTU_MIRROR" > /etc/apt/sources.list; \
    printf 'deb %s noble-updates main universe\n' "$UBUNTU_MIRROR" >> /etc/apt/sources.list; \
    printf 'deb %s noble-security main universe\n' "$UBUNTU_SECURITY_MIRROR" >> /etc/apt/sources.list; \
    rm -f /etc/apt/sources.list.d/ubuntu.sources; \
    apt-get -q -o Acquire::Languages=none -o Acquire::Retries=3 -o APT::Update::Error-Mode=any update; \
    DEBIAN_FRONTEND=noninteractive apt-get -q -y install --no-install-recommends ca-certificates openssh-server passwd procps sudo; \
    install -d -m 0755 /etc/ssh/authorized_keys; \
    rm -f /etc/ssh/ssh_host_*; \
    touch /var/lib/apt/lists/.lab-index-updated

COPY sshd_config /etc/ssh/sshd_config
COPY --chmod=0755 start-sshd lab-set-password /usr/local/sbin/
CMD ["/usr/local/sbin/start-sshd"]
