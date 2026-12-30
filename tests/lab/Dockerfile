ARG IMAGE=debian:trixie-slim
FROM ${IMAGE}
ARG ADMIN=provision
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 python3-apt sudo openssh-server ca-certificates curl acl && \
    useradd -m -s /bin/bash "$ADMIN" && \
    if [ "$ADMIN" = provision ]; then useradd -m -s /bin/bash worker; fi && \
    echo "$ADMIN ALL=(ALL) NOPASSWD: ALL" >/etc/sudoers.d/provision && \
    chmod 440 /etc/sudoers.d/provision && mkdir -p /run/sshd "/home/$ADMIN/.ssh" && \
    rm -f /etc/ssh/ssh_host_* && touch /etc/fleet-container-test
CMD ["sh", "-ec", "ssh-keygen -A; exec /usr/sbin/sshd -D -e -o PasswordAuthentication=no -o PermitRootLogin=no"]
