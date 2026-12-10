# StudyAI — Free Tier Production Deployment Guide (₹0/month)

**Recommended Setup (Single Render HTTPS URL for Mobile & Desktop):**
1. **Full-Stack App (React 19 + Vite + Django + OCR):** Render Free Web Service (`Dockerfile.backend` builds the responsive frontend and serves both `/` and `/api/` from a single HTTPS URL — zero CORS setup needed)
2. **Database + Persistent File Storage:** Supabase Free Tier (PostgreSQL + 1 GB Private Object Storage)
3. **AI & Email OTP (₹0 options):** Google Gemini API (Free Tier) + Brevo HTTPS API (300 free emails/day, no custom domain required) or Resend HTTPS API
4. **Optional Global Frontend CDN:** Cloudflare Pages (if you prefer hosting `frontend/` separately)

---

## Step 1: Set Up Supabase Free PostgreSQL & Storage

1. Create a free project at **https://supabase.com**.
2. Go to **Connect** (or **Project Settings -> Database -> Connection string -> URI**) and select **Session Pooler** (IPv4-compatible host `aws-*-<region>.pooler.supabase.com:5432`, required by Render free tier):
   ```
   postgresql://postgres.<PROJECT_REF>:<YOUR_DB_PASSWORD>@aws-0-<REGION>.pooler.supabase.com:5432/postgres?sslmode=require
   ```
3. Go to **Project Settings -> Data API / API Keys** and copy:
   - **Project URL** (`SUPABASE_URL`, e.g. `https://<PROJECT_REF>.supabase.co`)
   - **`service_role` secret key** (`SUPABASE_SERVICE_ROLE_KEY`)
4. Create a **Private** bucket named `studyai-documents` under **Storage**.

---

## Step 2: Deploy Complete App (Frontend + Backend + OCR) on Render (Free Tier)

1. Push your repository to GitHub (`main` branch).
2. In **https://dashboard.render.com**, click **New -> Blueprint** and select your `StudyAI` repository.
   - Render detects `render.yaml` (`runtime: docker`, `dockerfilePath: ./Dockerfile.backend`, `plan: free`) — **no local Docker installation required**.
   - During Docker build, Render automatically compiles `frontend/` (`npm run build`) and bundles it with Django + WhiteNoise + Tesseract OCR + Poppler.
3. Set these Environment Variables in Render:
   - `DATABASE_URL`: *(Your Supabase Session Pooler URI from Step 1)*
   - `SUPABASE_URL`: `https://<PROJECT_REF>.supabase.co`
   - `SUPABASE_SERVICE_ROLE_KEY`: *(Your Supabase `service_role` key)*
   - `GEMINI_API_KEY`: *(Free key from https://aistudio.google.com)*
   - `BREVO_API_KEY`: *(Free HTTPS key `xkeysib-...` from https://app.brevo.com)*
   - `BREVO_SENDER_EMAIL`: *(Your verified sender email in Brevo)*
   - `DEFAULT_FROM_EMAIL`: `StudyAI <your-verified-sender@gmail.com>`
   *(Leave `RESEND_API_KEY`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` empty unless switching email providers; `FRONTEND_URL` and `CORS_ALLOWED_ORIGINS` can stay empty for single-URL Render hosting.)*
4. Click **Apply** and wait for your live HTTPS URL (e.g., `https://studyai-backend.onrender.com`):
   - Visit **`https://<your-backend>.onrender.com/`** on desktop or mobile to open the StudyAI app directly.
   - Visit **`https://<your-backend>.onrender.com/api/health/`** to verify `"status": "online"`.

---

## Optional Step 3: Separate React + Vite Frontend on Cloudflare Pages

If you also want Cloudflare's global CDN in front of the static UI:
1. Go to **https://dash.cloudflare.com -> Workers & Pages -> Create -> Pages -> Connect to Git**.
2. Select your `StudyAI` repository and set:
   - **Framework preset:** `Vite`
   - **Root directory:** `frontend`
   - **Build command:** `npm run build`
   - **Build output directory:** `dist`
3. Add Environment Variables (Production):
   - `VITE_API_BASE_URL` = `https://<your-backend>.onrender.com` *(exact Render URL, no trailing slash)*
   - `VITE_USE_MOCKS` = `false`
4. Deploy and copy your `.pages.dev` URL back into Render's `FRONTEND_URL` and `CORS_ALLOWED_ORIGINS` variables, and set `CROSS_SITE_COOKIES=True`.

---

## Free-Tier Limitations to Know Honestly

- **Render Free Cold Starts (~30–50s):** Render Free Web Services sleep after 15 minutes of inactivity; the very first request wakes the container cleanly.
- **Render 512 MB RAM Ceiling:** `Dockerfile.backend` runs `1` Gunicorn worker x `4` threads with `--max-requests 400` and `DOCUMENT_PIPELINE_WORKERS=1` so PDF extraction, Tesseract OCR, and ReportLab PDF generation stay inside 512 MB RAM. Huge scanned PDFs (`>50–100 pages`) should be split into smaller chapters.
- **Render Ephemeral Local Disk:** Uploaded user documents are stored permanently in **Supabase Storage** (`1 GB` free) via `storage_service.py` rather than relying on Render's temporary local filesystem.
- **Resend / Gmail OTP Limits:** Free email tiers allow ~100–300 OTP emails/day (`RESEND_API_KEY` or Gmail SMTP App Password). Resend's default `onboarding@resend.dev` sender only sends to your own verified Resend email unless you attach a free custom domain.
