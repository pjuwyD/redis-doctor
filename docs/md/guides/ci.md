# CI integration

`analyze --fail-on critical` returns a non-zero exit code when problems are found,
so it drops straight into a pipeline as a health gate. See the full
[exit-code contract](../output-and-exit-codes.md#exit-codes).

## GitHub Actions

```yaml
- name: Redis health gate
  run: |
    pipx install redis-doctor
    redis-doctor analyze "$REDIS_URL" --fail-on critical --require-complete \
      --sample-size 5000000 --max-scan-seconds 300
  env:
    REDIS_URL: ${{ secrets.REDIS_URL }}
```

Up to 10,000 keys you can leave out the two scan limits, see
[Large databases](#large-databases).

Archive a JSON report as an artifact and compare across runs:

```yaml
- name: Redis report
  run: redis-doctor analyze "$REDIS_URL" --format json --output redis-report.json --no-fail
- uses: actions/upload-artifact@v4
  with:
    name: redis-report
    path: redis-report.json
```

## Large databases

By default a run samples 10,000 keys, so on a larger database exit code `0` can mean
"nothing found in the part I checked". To rule that out, the GitHub Actions and
GitLab examples raise `--sample-size` and `--max-scan-seconds` so the run reads everything,
and `--require-complete` makes it fail if it couldn't. Needs redis-doctor 1.2.0 or later.
Such a run needs about 0.5 GB of memory per million keys.

Exit code `6` means something wasn't covered. This includes modules skipped because the
user lacks a permission; leave those out with `--skip`.

## GitLab CI

```yaml
redis-health:
  image: python:3.11-slim
  script:
    - pip install redis-doctor
    - >-
      redis-doctor analyze "$REDIS_URL" --fail-on critical --require-complete
      --sample-size 5000000 --max-scan-seconds 300
```

## Kubernetes CronJob

This one runs every hour, so it checks a sample instead of reading
[all keys](#large-databases) each time.

```yaml
apiVersion: batch/v1
kind: CronJob
metadata:
  name: redis-doctor
spec:
  schedule: "0 * * * *"
  jobTemplate:
    spec:
      template:
        spec:
          restartPolicy: Never
          containers:
            - name: redis-doctor
              image: pjuwy/redis-doctor:latest
              args: ["analyze", "redis://my-redis:6379", "--fail-on", "critical"]
```

## Tips

- Use `--fail-on warning` for a stricter gate (exit `1` on warnings, `2` on
  criticals).
- Use `--no-fail` when you only want to capture a report, not gate the build.
- Pass credentials via `REDIS_DOCTOR_PASSWORD` / `REDIS_DOCTOR_USERNAME` rather
  than embedding them in the URL — the password is redacted from output either way
  ([Safety](../safety.md)).
- Disable noisy rules for your environment in a committed `redis-doctor.yml`
  ([Configuration](../configuration.md)).
