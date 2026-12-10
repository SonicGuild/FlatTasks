#!/usr/bin/env bash
# Build the flat-tasks.com site into dist/: the pages in site/ (with _headers for Cloudflare),
# plus the schemas, the agent skill (as files and as a zip) and the example board, so every
# link on the site resolves. Needs only bash and python3.
#
#   tools/build_site.sh && npx wrangler dev       preview at http://localhost:8787
#   tools/build_site.sh && npx wrangler deploy    publish (see wrangler.jsonc)
set -euo pipefail
cd "$(dirname "$0")/.."

rm -rf dist
cp -R site dist
cp -R schema dist/schema
mkdir -p dist/skills
cp -R skills/flattasks dist/skills/flattasks
cp -R example dist/example
find dist -name '__pycache__' -type d -prune -exec rm -rf {} +
find dist -name '.DS_Store' -delete
rm -f dist/example/.gitignore

python3 - <<'EOF'
import zipfile
from pathlib import Path

# The skill as one download, unpacking to flattasks/.
with zipfile.ZipFile("dist/flattasks-skill.zip", "w", zipfile.ZIP_DEFLATED) as z:
    for path in sorted(Path("skills/flattasks").rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            info = zipfile.ZipInfo.from_file(path, path.relative_to("skills"))
            z.writestr(info, path.read_bytes(), zipfile.ZIP_DEFLATED)

pages = ["", "basics", "syntax", "playground", "license"]
urls = "".join(f"  <url><loc>https://flat-tasks.com/{p}</loc></url>\n" for p in pages)
Path("dist/sitemap.xml").write_text(
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}</urlset>\n')
Path("dist/robots.txt").write_text("User-agent: *\nAllow: /\n\nSitemap: https://flat-tasks.com/sitemap.xml\n")
EOF

echo "built dist/ ($(find dist -type f | wc -l | tr -d ' ') files)"
