# LegendKeeper connector for Claude

Lets Claude read your LegendKeeper wiki, and fill it once you allow that. It runs on Google Cloud Run in a project of its own, and only accepts the Google accounts you list.

## What Claude can do

| Tool | Does |
| --- | --- |
| `check_connection` | Names the wiki, who is signed in, and whether changes are allowed |
| `search`, `list_pages`, `read_page` | Find and read pages. Marks what is hidden from players |
| `create_page` | Makes a page, hidden from players unless you ask otherwise |
| `add_to_page`, `edit_block` | Adds text, or replaces one paragraph, list or box |

The last three only exist when `ALLOW_WRITING=true`. Claude cannot delete, move, rename or unhide anything. It does not read maps, boards or timelines, and cannot change stats, infoboxes or images.

## How it is protected

- **The address is open to the internet**, because Claude has to reach it before you sign in. The app refuses everyone whose Google account is not in `ALLOWED_EMAILS`.
- **It can read your DM secrets.** What Claude reads becomes part of that Claude chat.
- **The LegendKeeper key** is kept in Google's Secret Manager. Only this app's own identity can read it. It is never sent to Claude or logged.
- **Previews:** the first call of a change only returns a preview and a code. The code fits that exact change. This makes sure that a preview always comes first, but not that you saw it. To be asked every time, set these tools to need approval in Claude's connector settings.
- **Your edits win:** if a page changed since Claude read it, the change is refused.

## Put it online

Open [Cloud Shell](https://shell.cloud.google.com). Run one block at a time and read what comes back before the next one.

### 1. Create the project

```sh
export PROJECT_ID="legendkeeper-$(date +%y%m%d)-$RANDOM"
export REGION=europe-west1
gcloud projects create "$PROJECT_ID" --name="LegendKeeper connector"
gcloud config set project "$PROJECT_ID"
gcloud billing accounts list
```

**You should see** your billing account. Paste its ID in place of `PASTE-HERE`. This links the project to your card:

```sh
gcloud billing projects link "$PROJECT_ID" --billing-account='PASTE-HERE'
```

Set a budget alert: open [Budgets](https://console.cloud.google.com/billing/budgets), choose **Create budget**, pick this project and fill in $5. It sends an email. It does not stop the spending.

Then turn on what the connector needs:

```sh
gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com secretmanager.googleapis.com
export PROJECT_NUMBER=$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')
export MY_EMAIL=$(gcloud config get-value account)
export PUBLIC_URL="https://legendkeeper-${PROJECT_NUMBER}.${REGION}.run.app"
echo "$PROJECT_ID"; echo "$MY_EMAIL"; echo "$PUBLIC_URL/mcp"
```

**You should see** the project, your address and the connector's address. Write down the first and the last. If Cloud Shell closes, see "Picking up again" below.

### 2. Set up the Google sign-in

1. Open [Branding](https://console.cloud.google.com/auth/branding), **check that the new project is selected at the top**, and choose **Get started**. Fill in a name and your address, and set the audience to **External**.
2. Open [Audience](https://console.cloud.google.com/auth/audience) and add your own address under **Test users**.
3. Open [Clients](https://console.cloud.google.com/auth/clients), choose **Create client**, then **Web application**. Name: `Claude`.
4. Under **Authorized redirect URIs**, add exactly this:

   ```
   https://claude.ai/api/mcp/auth_callback
   ```

5. Choose **Create** and save the client ID and secret in your password manager. The secret only goes into Claude in step 5.

Back in Cloud Shell, with your client ID (this is not a secret):

```sh
export CLIENT_ID='PASTE-HERE'
```

### 3. Store the LegendKeeper key

In LegendKeeper, open Project Settings → Developers → API Keys and create a key. **Start with a spare test project.** Choose the **Admin** role: a Member key cannot make hidden pages and may not see everything.

Run this first line on its own. It waits, and shows nothing while you paste the key and press Enter:

```sh
read -rs LK_KEY
```

```sh
gcloud iam service-accounts create legendkeeper --display-name="LegendKeeper connector"
printf %s "$LK_KEY" | gcloud secrets create legendkeeper-key --data-file=-
unset LK_KEY
gcloud secrets add-iam-policy-binding legendkeeper-key \
  --member="serviceAccount:legendkeeper@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role=roles/secretmanager.secretAccessor
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${PROJECT_NUMBER}-compute@developer.gserviceaccount.com" \
  --role=roles/run.builder --condition=None
```

The connector's identity may read this one secret and nothing else. The last command lets Google's build service package the app. If a command says an account does not exist, wait a minute and repeat it.

### 4. Put it online ⚠️ this address is open to the internet

Get the code. If Cloud Shell is not signed in to GitHub, run `gh auth login --hostname github.com --git-protocol https --web` first.

```sh
cd ~ && gh repo clone RemcoNAV/legendkeeper && cd legendkeeper && ls
```

**You should see** `app.py` and `Dockerfile`. Then:

```sh
gcloud run deploy legendkeeper --source . --region="$REGION" \
  --allow-unauthenticated \
  --service-account="legendkeeper@${PROJECT_ID}.iam.gserviceaccount.com" \
  --set-env-vars="PUBLIC_URL=${PUBLIC_URL},GOOGLE_CLIENT_ID=${CLIENT_ID},ALLOWED_EMAILS=${MY_EMAIL},ALLOW_WRITING=false" \
  --set-secrets="LEGENDKEEPER_API_KEY=legendkeeper-key:latest" \
  --min-instances=0 --max-instances=1 --memory=512Mi
```

Check that the door is closed:

```sh
curl -si "$PUBLIC_URL/mcp" | grep -iE '^HTTP|www-authenticate'
```

**You should see** `401` and a line with `resource_metadata`. If you see `200`, run the Undo step.

### 5. Connect Claude

1. Open [Connectors](https://claude.ai/customize/connectors) and add a custom connector. Name: `LegendKeeper`. Address: the one ending in `/mcp`.
2. Enter the client ID and client secret from step 2, and connect with the Google account you listed.
3. In a new chat, ask: `Use LegendKeeper to check the connection, then list my pages.`
4. Also try to connect with another Google account. **It should be refused.** Do this before you store the key of your real wiki.

## Allow changes

```sh
gcloud run services update legendkeeper --region=europe-west1 --update-env-vars=ALLOW_WRITING=true
```

Use `false` to switch it off again. If Claude does not show the new tools, disconnect and connect the connector again.

## Switch to your real wiki

Create a key in that LegendKeeper project, then run the first line on its own and paste it:

```sh
read -rs LK_KEY
```

```sh
printf %s "$LK_KEY" | gcloud secrets versions add legendkeeper-key --data-file=-
unset LK_KEY
gcloud run services update legendkeeper --region=europe-west1 --update-secrets=LEGENDKEEPER_API_KEY=legendkeeper-key:latest
```

Then ask Claude to check the connection. It should name your real wiki. If it still names the test project, repeat the deploy command from step 4.

## Picking up again

If Cloud Shell closed, set the names again, with your own project ID and client ID:

```sh
export PROJECT_ID='PASTE-HERE' CLIENT_ID='PASTE-HERE' REGION=europe-west1
gcloud config set project "$PROJECT_ID"
export PROJECT_NUMBER=$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')
export MY_EMAIL=$(gcloud config get-value account)
export PUBLIC_URL="https://legendkeeper-${PROJECT_NUMBER}.${REGION}.run.app"
```

## Put a new version online

```sh
cd ~/legendkeeper && git pull
gcloud run deploy legendkeeper --source . --region=europe-west1
```

This keeps the settings and the key.

## Cost

Normally nothing, or cents a month for storing the packaged app. Google's free allowances cover personal use, and are shared with other projects on the same billing account. A flood of requests could cost about $60 a month in running time, plus $0.40 per million requests.

## Undo

```sh
gcloud run services delete legendkeeper --region=europe-west1
```

Then remove the connector in Claude and revoke the key in LegendKeeper. Deleting the whole Google Cloud project removes the rest.

## Tests

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

The tests never contact LegendKeeper or Google. A stand-in checks every request against `tests/openapi.json`, LegendKeeper's own description of its API (from `@legendkeeper/sdk` 4.2.0, MIT licence, © 2026 Algorific LLC).
