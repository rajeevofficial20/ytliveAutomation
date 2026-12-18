# Daily GK / Quiz 9:16 Vertical YouTube Shorts Live (2 Hours, 100% Free on GitHub Actions)

Roz automatic **2 ghante ka 9:16 Vertical Shorts Live** chalane ke liye complete cloud pipeline:
- **Daily New Content:** Free Gemini API se roz naye GK/GS questions (rotating daily themes)
- **Natural Hindi/Hinglish Voiceover:** Free Edge-TTS (`hi-IN-MadhurNeural`) + procedural countdown ticks & answer chime
- **Shorts Live Safe-Zone UI:** `720x1280` vertical neon quiz cards (Question + Options top 68% mein rakhe gaye hain taaki YouTube Live Chat Option D ko cover na kare)
- **Auto-Create & Auto-End Live:** YouTube Data API v3 (`liveBroadcasts` + `liveStreams` with `variable` vertical support) + FFmpeg RTMP auto-reconnect loop

---

## Zaroori Rule (Free Unlimited Minutes)
Daily 2 ghante = ~3,600 minutes/month. GitHub Actions mein **Private Repo** par sirf 2,000 free minutes/month milte hain, jabki **Public Repo par unlimited free minutes** milte hain.
- Is repo ko **Public** banayein.
- Apne API keys aur tokens **kabhi code mein mat likhein** — sirf **GitHub Secrets** mein save karein (Public repo mein bhi Secrets 100% encrypted aur hidden rehte hain).

---

## Setup Steps (Sirf 1 Baar Karna Hai)

### Step 1: YouTube Live Enable & Google Cloud OAuth
1. YouTube Studio > **Go Live** mein jaakar verify karein ki channel par Live Streaming enabled hai (pehli baar enable karne par 24 hours lagte hain).
2. [Google Cloud Console](https://console.cloud.google.com/) mein **YouTube Data API v3** enable karein.
3. **OAuth Consent Screen** set karein (External > Test users mein apna YouTube Gmail add karein).
4. **Credentials > Create Credentials > OAuth client ID > Desktop app** banayein aur JSON file download karke is folder mein `client_secret.json` naam se save karein.

### Step 2: Windows par 1-Click Refresh Token Nikalein
1. `setup_token.bat` par double-click karein.
2. Browser mein apne YouTube channel wale Gmail se login karke permission allow karein.
3. Terminal mein aapko `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, aur `YT_REFRESH_TOKEN` mil jayenge.

### Step 3: Public GitHub Repo + Secrets Add Karein
1. Is folder ko ek naye **Public** GitHub repo mein push karein (`client_secret.json` `.gitignore` mein hai, wo upload nahi hoga).
2. GitHub Repo > **Settings > Secrets and variables > Actions > New repository secret** mein ye 4 secrets add karein:
   - `GEMINI_API_KEY` (Free key from [Google AI Studio](https://aistudio.google.com/apikey))
   - `YT_CLIENT_ID`
   - `YT_CLIENT_SECRET`
   - `YT_REFRESH_TOKEN`

### Step 4: Pehla Test Run Karein
1. GitHub Repo > **Actions > Daily GK Shorts Live (2 Hours) > Run workflow** click karein.
2. Pehle test ke liye `duration_minutes = 5`, `num_questions = 5`, `privacy = unlisted` rakh kar test kar sakte hain.
3. Sab sahi chalne par daily default `120` min + `public` automatic chalega!

### Step 5: Exact Daily Time Trigger (`cron-job.org` — Optional par Recommended)
GitHub ka built-in cron kabhi-kabhi 15-40 min late chalta hai. Exact IST time (jaise roz shaam 7:00 PM IST) ke liye:
1. GitHub > Settings > Developer settings > Personal access tokens (Fine-grained) > `Actions: Read and write` permission wala token banayein.
2. [cron-job.org](https://cron-job.org/) par free daily cron job banayein:
   - **Method:** `POST`
   - **URL:** `https://api.github.com/repos/<YOUR_USERNAME>/<YOUR_REPO>/actions/workflows/daily_gk_live.yml/dispatches`
   - **Headers:**
     - `Authorization: Bearer <YOUR_GITHUB_PAT>`
     - `Accept: application/vnd.github+json`
   - **Body:** `{"ref":"main","inputs":{"duration_minutes":"120","num_questions":"25","privacy":"public"}}`
