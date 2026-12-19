# Security policy

Please report vulnerabilities privately through GitHub's "Report a vulnerability" (Security tab of https://github.com/oskerine/pytest-mailosaur) or by email to alasdair.thichonov@outlook.com. Do not open a public issue.

The plugin sends your Mailosaur API key only to the configured Mailosaur API base URL (https://mailosaur.com by default) over HTTPS, using HTTP Basic authentication. It never logs the key, and error messages do not include it.
