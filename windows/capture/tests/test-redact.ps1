. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
# Each case: the text, and the secret substring that must not survive.
$cases = @(
  @('key sk-ant-api03-AbCdEfGhIjKlMnOpQrStUv here', 'AbCdEfGhIjKlMnOpQrStUv'),
  @('openai sk-proj-1234567890abcdefghij', '1234567890abcdefghij'),
  @("gh token ghp_$('a' * 36)", ('a' * 36)),
  @('slack xoxb-1234567890-abcdefghij', '1234567890-abcdefghij'),
  @('aws AKIAABCDEFGHIJKLMNOP', 'AKIAABCDEFGHIJKLMNOP'),
  @('jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U', 'dozjgNryP4J3jVmNHl0w5N'),
  @('Authorization: Bearer abcdef123456789xyz', 'abcdef123456789xyz'),
  @('login password=Hunter2! done', 'Hunter2'),
  @('pwd: "s3cr3t value" ok', 's3cr3t'),
  @('token = abc123def', 'abc123def'),
  @('api_key: zz9988776655', 'zz9988776655'),
  @('Server=db1;Database=x;User Id=sa;Password=P@ss;', 'P@ss'),
  @('postgres://admin:hunter2@db.local:5432/x', 'hunter2'),
  @('before <private>my ssn 123-45-6789</private> after', '123-45-6789'),
  # Episodes keep commands, so the shapes a command line carries are covered too.
  @("-----BEGIN RSA PRIVATE KEY-----`nMIIEpAIBAAKCAQEA7bq`nabcDEF==`n-----END RSA PRIVATE KEY-----", 'MIIEpAIBAAKCAQEA7bq'),
  @('-----BEGIN OPENSSH PRIVATE KEY----- b3BlbnNzaC1rZXktdjEAAAAA -----END OPENSSH PRIVATE KEY-----', 'b3BlbnNzaC1rZXktdjEAAAAA'),
  @('google AIzaSyA1234567890abcdefghijklmnopqrstu', 'AIzaSyA1234567890abcdefghijklmnopqrstu'),
  @('stripe sk_live_51H8abcdefghijklmnopqrst', '51H8abcdefghijklmnopqrst'),
  @('gitlab glpat-AbCdEfGhIjKlMnOpQrSt', 'AbCdEfGhIjKlMnOpQrSt'),
  @('hf hf_AbCdEfGhIjKlMnOpQrStUvWxYz012345', 'AbCdEfGhIjKlMnOpQrStUvWxYz012345'),
  @('npm npm_AbCdEfGhIjKlMnOpQrStUvWxYz0123456789', 'AbCdEfGhIjKlMnOpQrStUvWxYz0123456789'),
  @('gh fine-grained github_pat_11ABCDEFG0123456789_abcdefghijklmnopqrstuvwxyz', '11ABCDEFG0123456789_abcdefghijklmnopqrstuvwxyz'),
  @('mysql -u root -pS3cretPass db', 'S3cretPass'),
  @('$env:ANTHROPIC_API_KEY = "sk-ant-zz"; set OPENAI_API_KEY=abc123zz', 'abc123zz'),
  @('aws_secret_access_key = wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY', 'wJalrXUtnFEMI')
)
foreach ($c in $cases) {
  $out = Protect-Text $c[0]
  T "redacts: $($c[0].Substring(0, [Math]::Min(24, $c[0].Length)))" ((-not $out.Contains($c[1])) -and $out.Contains('[REDACTED]'))
}
T 'keeps the host of a credentialed URL' ((Protect-Text 'postgres://admin:hunter2@db.local:5432/x').Contains('db.local'))
T 'keeps the text around a private block' ((Protect-Text 'before <private>x</private> after') -eq 'before [REDACTED] after')
$plain = 'the password policy is strict; we talked about tokens and secrets in general'
T 'leaves ordinary prose alone' ((Protect-Text $plain) -eq $plain)
# JSON-quoted keys, CLI flags, curl -u, Azure keys, a cut-off PEM block, webhook URLs.
# The same file feeds tests/test_meridian_redact_shapes.py, so the Python list is checked on the same text.
$shapes = [IO.File]::ReadAllText((Join-Path $Fixtures 'redact-shapes.json'), [Text.UTF8Encoding]::new($false)) | ConvertFrom-Json
foreach ($c in $shapes.redact) {
  $out = Protect-Text ([string]$c[0])
  T "redacts: $(([string]$c[0]).Substring(0, [Math]::Min(30, ([string]$c[0]).Length)))" ((-not $out.Contains([string]$c[1])) -and $out.Contains('[REDACTED]'))
}
foreach ($k in $shapes.keep) { T "keeps: $k" ((Protect-Text ([string]$k)) -eq [string]$k) }
Done
