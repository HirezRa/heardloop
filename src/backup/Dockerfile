# Backup service: nightly pg_dump + media archive, restore on demand (see docs/GUIDE.md, section 10).
# Same major version as the `db` service, so pg_dump and pg_restore match the server.
FROM postgres:17-alpine@sha256:84962f84a57fd2e6333de040999ad81cb6497e10bbf428579955fec06c5db325

RUN apk add --no-cache openssl tzdata \
    && addgroup -g 10070 hlbackup \
    && addgroup postgres hlbackup

COPY backup.sh restore.sh entrypoint.sh /usr/local/bin/
RUN chmod 0555 /usr/local/bin/backup.sh /usr/local/bin/restore.sh /usr/local/bin/entrypoint.sh

# The image's own unprivileged user. Compose adds read_only, tmpfs /tmp, cap_drop ALL, no-new-privileges.
# Group hlbackup (gid 10070): data files are 0640 so the API (same group) can restore without world-readable dumps.
USER postgres

# The base image's entrypoint starts a database server; this service never does.
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD []
