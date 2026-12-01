# SonarQube access setup

Read this only when the bundled script cannot authenticate, reach the host, or resolve
the project.

## Missing token

Ask the user to create a token in SonarQube under **My Account > Security**. Never ask
them to paste the token into chat or command history. The script resolves credentials
in this order:

1. `SONAR_TOKEN`
2. `.sonar-token` at the repository root
3. `~/.sonar-token`

The list above is resolution precedence, not a recommendation. For safety, prefer
`SONAR_TOKEN` from the user's secret manager, or `~/.sonar-token` with mode `600`. A
repository `.sonar-token` is the least safe choice: the script reads it before
`~/.sonar-token`, so use it only as a last resort — first add it to `.gitignore`, then
verify `git status --short -- .sonar-token` does not list it.

## Wrong host or authentication failure

Set `SONAR_HOST` (or pass `--host <URL>`) to your SonarQube server URL (for example,
`https://sonarqube.example.com` or `https://sonarcloud.io`).

- `401`: the token is missing, expired, or invalid.
- `403`: the token lacks browse permission for the project.
- Connection/DNS/TLS error: report the exact error; do not treat the project as clean.

## Wrong project key

Use the exact key from, in order:

1. SonarQube URL query parameters such as `id=` or `projectKey=`.
2. CI scanner arguments or repository Sonar configuration.
3. `sonar.projectKey` in `sonar-project.properties`.
4. The user.

Repository names are only guesses; Sonar keys are often namespaced. Retry with
`--project <exact-key>`.
