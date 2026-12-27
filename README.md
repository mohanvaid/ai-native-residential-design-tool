# AI Home Makeover Studio

A runnable **local, single-user** FastAPI web application with a responsive frontend, persistent projects, multiple rooms and photos, genuine vision analysis and genuine image editing via OpenAI APIs, before/after slider, indicative INR budgets, and PDF export. Your three uploaded photographs are bundled as a starter project.

## Run

1. Install Python 3.10+.
2. From this folder run `python -m pip install -r requirements.txt`.
3. Set the environment variable `OPENAI_API_KEY` to **your own** API key. Never paste it into the web UI or commit it to source control.
4. Run `uvicorn server:app --host 127.0.0.1 --port 8000`.
5. Open `http://127.0.0.1:8000` and choose **Load my photos** if the starter project was not loaded automatically.

API calls incur provider charges. Without an API key, project management, photo upload, budget planning and PDF export work, while AI analysis and generation explicitly report that AI is unavailable. No fake AI results are displayed.

## Privacy / deployment

**This is a local prototype, not a public production service.** It binds to localhost and has no account authentication, multi-user isolation, rate limiting or cloud storage. Do not expose it directly to the internet. Photos and SQLite data are stored under `private_data/`, which is created at runtime and should be backed up and protected by OS permissions. The uploaded photos are transmitted to the configured AI provider when you request analysis or image editing. For public deployment add user authentication, per-user ownership checks, HTTPS, encrypted object storage, upload malware scanning, deletion/export workflows, CSRF protection and quotas.

## Design limitations

- A photograph does not provide verified dimensions, electrical ratings, structural safety, or reliable unseen geometry. The filename dimensions are flagged as unconfirmed.
- The image edit preserves the input view as a *prompted intention*, not a geometric guarantee. It can hallucinate or shift details. Multiple views can be uploaded for analysis, but each generation edits the first original view only. Multi-angle *consistent* 3D rendering is not implemented.
- Budgets are explicitly **illustrative allowances**, not live local retailer prices. They do not promise local availability or include site-specific labour.
- Electrical, gas, ventilation, Vastu and structural changes require human review. No compliance certification is provided.
- Project data is saved to local SQLite, not a hosted cloud account.

Image editing uses the documented OpenAI image edit endpoint with `gpt-image-1`, and photo analysis uses the Responses API with image inputs. Model access and output may depend on your API account.

## OpenAI image-edit configuration

1. Open the `.env` file in this project folder (the same folder as `server.py`).
2. Replace `PASTE_YOUR_OPENAI_API_KEY_HERE` with your own OpenAI API key. Do not share or commit this file.
3. Install dependencies with `pip install -r requirements.txt`.
4. Restart the app so the server reloads the environment settings.

The configured image model is `gpt-image-2`. Image API usage may incur separate API charges; a ChatGPT subscription does not itself provide API credits.

