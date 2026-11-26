# Clearbrook Ops — Static Studio Site (`clearbrookops.com`)

Ultra-fast, zero-cost (`₹0`) 1-page static website hosted on **GitHub Pages** for `clearbrookops.com`.

## Deploy in 3 Minutes (`₹0`)
1. Create an empty public repo on GitHub (`clearbrookops`) named **`clearbrookops-site`**.
2. Push this folder:
   ```powershell
   cd "c:\Users\harsh\OneDrive\Desktop\SECOND BRAIN\Business\projects\clearbrookops-site"
   git init -b main
   git config user.name "Clearbrook Ops"
   git config user.email "clearbrookops@gmail.com"
   git add .
   git commit -m "Initial launch: Clearbrook Ops studio site"
   git remote add origin https://github.com/clearbrookops/clearbrookops-site.git
   git push -u origin main
   ```
3. In GitHub repo → **Settings → Pages**:
   - **Source:** Deploy from a branch → Branch: `main` / `/ (root)` → **Save**.
   - **Custom domain:** `clearbrookops.com` (auto-loaded from `CNAME`) → wait 2 min, then check **Enforce HTTPS**.
4. In **Porkbun DNS** for `clearbrookops.com` (**DO NOT touch your existing `MX`, `SPF`, `DKIM`, or `DMARC` TXT records!**):
   - Add `4` `A` records for `@` (blank host) pointing to GitHub Pages IPs:
     - `185.199.108.153`
     - `185.199.109.153`
     - `185.199.110.153`
     - `185.199.111.153`
   - Add `1` `CNAME` record for `www` pointing to `clearbrookops.github.io`.
