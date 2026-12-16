"""Read a Postgres URI on stdin and print it with the password URL-encoded.

Supabase's generated passwords can contain characters such as @, #, / or ?,
which break URI parsing unless encoded. Square brackets left over from the
[YOUR-PASSWORD] placeholder are removed. Never prints anything but the URI.
"""

import sys
from urllib.parse import quote, unquote

raw = sys.stdin.read().strip().strip('"').strip("'")
scheme, sep, rest = raw.partition("://")
if not sep:
    sys.exit("not a URI")
userinfo, at, hostpart = rest.rpartition("@")
if not at:
    sys.exit("URI has no user part")
user, colon, password = userinfo.partition(":")
if password.startswith("[") and password.endswith("]"):
    password = password[1:-1]
password = quote(unquote(password), safe="")
print(f"{scheme}://{user}{colon}{password}@{hostpart}")
