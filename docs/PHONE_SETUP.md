# Phone setup: Steps 3 to 5

## How it works

1. A call comes in on your phone.
2. A Telegram message arrives: "Incoming call. If this person asks for money, tap to add Voice Shield."
3. You tap the link. A page opens with one button, **Call me now**.
4. Voice Shield rings your phone through Twilio. You choose **Hold and accept**, then **Merge calls**.
5. Voice Shield listens to the call. The verdict arrives on Telegram, and on the dashboard.

Why Voice Shield calls you, and you do not dial it: Twilio's India page says a normal Twilio number may not be
reachable from inside India (only toll-free is listed). Twilio calling an Indian phone is allowed.

## What you need

- A Twilio trial account (free, no credit card).
- Telegram on your phone.
- `cloudflared` (a free tool that gives your laptop a public web address, no account).
- Your phone number with country code, for example `+919876543210`.
- For Part F only: an Android phone.

Do the parts in order. Each one can be tested before the next.

## Part A: Telegram alerts (10 minutes)

1. In Telegram, search for **@BotFather** and send `/newbot`. Follow the questions. Copy the **token** it gives you.
2. Open your new bot in Telegram and send it any message, such as `hi`.
3. In a browser open `https://api.telegram.org/bot<TOKEN>/getUpdates` (put your token in place of `<TOKEN>`).
   Find `"chat":{"id":123456789` and copy that number. That is your chat id.
4. Copy `.env.example` to `.env`. Then **change the lines that are already in it**. Do not paste new lines
   above the old ones: if a name appears twice, the last one wins, and the old empty one comes last.
   Each of these names must appear once, with your value after the `=`:
   ```
   ALERT_CHANNEL=telegram
   TELEGRAM_BOT_TOKEN=<your token>
   TELEGRAM_CHAT_ID=<your chat id>
   ADD_KEY=<make up a long random word, for example kettle-orbit-7391>
   ```
   Save the file, then check it. This prints which settings are filled and never shows your secrets:
   ```
   python tools/check_env.py
   ```
   It says "No problems found." when the file is right, and tells you what to fix when it is not.
5. Start the server (mock detector, to test the plumbing). The first lines it prints say whether `ADD_KEY` is set:
   ```
   $env:DETECTOR="mock"
   python -m uvicorn app.main:app --port 8000 --env-file .env
   ```
6. In your browser open `http://localhost:8000/event/incoming-call?key=<ADD_KEY>&caller=%2B911234567890`.

You should get a Telegram message within seconds. The link in it will say `localhost` until Part B.
If you see `{"alert":"failed"}`, check the server window for the reason (usually a wrong token or chat id).

## Part B: A public address

Your phone and Twilio cannot reach `localhost`. In a second terminal:
```
winget install Cloudflare.cloudflared
cloudflared tunnel --url http://localhost:8000
```
It prints an address like `https://something-random.trycloudflare.com`. Put it in `.env`:
```
PUBLIC_URL=https://something-random.trycloudflare.com
```
Restart the server. Open that address on your phone. You should see the Voice Shield dashboard.

The address changes every time you start `cloudflared`. Update `PUBLIC_URL` and restart the server each time.
Cloudflare says quick tunnels are for testing only. WebSockets work, which is what the live audio needs.

## Part C: Twilio trial account

1. Sign up at twilio.com. No credit card is needed. Your sign-up phone number is verified automatically.
2. In the Console, get a phone number that supports voice (Phone Numbers, Buy a number). Choose the free trial number.
3. Copy your **Account SID** and **Auth Token** from the Console home page.
4. Add to `.env`:
   ```
   TWILIO_ACCOUNT_SID=<sid>
   TWILIO_AUTH_TOKEN=<token>
   TWILIO_NUMBER=<your Twilio number, like +14155550100>
   USER_PHONE=<your own phone, like +919876543210>
   ```

What Twilio says about trial accounts: you can only call verified numbers (up to 5), voice is limited to the
country you signed up in, and you get 75 voice minutes. Trials last 30 days.
From memory, and not checked: trial calls may play a short Twilio message first, and ask you to press a key.

Keep `.env` private. Anyone with the Auth Token can use your account.

## Part D: First call (no scammer needed)

1. Server and tunnel running, mock detector, `PUBLIC_URL` set.
2. Open `https://<your tunnel>/add?key=<ADD_KEY>` on your phone. Press **Call me now**.
3. Your phone rings. Answer it. You should hear: "Voice Shield is checking this call for A I voices."
4. Talk for about 15 seconds.
5. Watch the dashboard: the call appears, windows get scored, a verdict shows.
   With the mock detector you will see a MOCK banner. That is expected.
6. The verdict also arrives on Telegram.

If the phone does not ring:

| What you see | Likely cause |
|---|---|
| Page says "Could not call you" | Check the server window. Often a wrong SID, token or number in `.env` |
| Twilio error about unverified number | Verify `USER_PHONE` in the Twilio Console |
| Twilio error about country or permissions | Trial voice is limited to your sign-up country. Check Voice Geographic Permissions in the Console |
| Phone rings but you hear an error | `PUBLIC_URL` is wrong or the tunnel is down. The address changes on each start |
| Call connects but the dashboard stays empty | The WebSocket did not connect. Check the tunnel window and the server window |

## Part D2: Two ways to bring Voice Shield into a call

**Way 1: Voice Shield rings you.** Press **Call me now**, choose **Hold and accept**, then **Merge calls**.
This needs **call waiting** on your SIM. If call waiting is off, the network tells Twilio "busy" and your phone
never rings (Twilio's call log shows `busy`). Check with `*#43#`, turn on with `*43#`, or use Phone settings.
I could not verify these codes for every Indian carrier.

**Way 2: you dial Voice Shield.** A phone can place a call while it is on a call. Tap **Add call**, dial the
Twilio number, then tap **Merge calls**. The Telegram message and the add page show the number.
On startup the server sets the Twilio number's Voice URL to your tunnel address, because that address changes
every time. Look for this line in the server window: `Dial-in: +1... now sends calls to https://.../voice/incoming`.
Without it Twilio plays its own demo message and hangs up.

Notes: your carrier may charge for the call to a US number. Trial accounts may play a short Twilio message
and ask you to press a key first. Set `SET_VOICE_URL=0` in `.env` to switch the automatic update off.

### Wait for "Detector ready" before calling

With `DETECTOR=huggingface` the server loads the model when it starts. This can take 10 to 60 seconds.
Wait for the line `Detector ready. You can make calls now.` before you call. If you call too early, the
dashboard shows "0 windows scored" and later "dropped (detector too slow)".

## Adding a second phone of your own

1. In the Twilio Console, open Phone Numbers, then Verified Caller IDs, and add the second number (Twilio sends a code).
2. In `.env`, put both numbers on the one `USER_PHONE=` line, separated by a comma, no spaces needed:
   `USER_PHONE=+919876543210,+919123456789`
3. Restart the server. The add page now shows one button per phone.
4. Dialling the Voice Shield number works from any phone with no change.
5. Install Telegram on the second phone and sign in with the same account. The messages arrive on both phones.
6. For the automatic alert on the second phone, make the same MacroDroid macro there.

## Adding another person

Do this once for each new person. They must know that Voice Shield listens to their call audio.

1. **Telegram:** they install Telegram, open your bot, and press **Start** (or send `hi`).
2. **Their chat id:** open `https://api.telegram.org/bot<TOKEN>/getUpdates` in your browser and find their message.
   Copy the number after `"chat":{"id":`. (If the list is long, search for their name.)
3. **Twilio (only if Voice Shield should ring them):** Console, Phone Numbers, Verified Caller IDs, add their number.
   Trial accounts allow 5. If they dial in themselves, skip this.
4. **`.env`:** add one line, each person as `phone=chat_id`, separated by commas, no spaces needed:
   `PEOPLE=+916300890844=111111111,+919876543210=222222222`
   Put yourself on the list too if you want your own alerts to go to your own chat (they do anyway by default).
5. **Restart the server.** The start-up lines should say `PEOPLE: 2 person(s) with their own Telegram chat`.

What changes: alerts for a call on their number go to their chat, and their link rings only their phone.
Anyone not on the list still gets their alerts sent to `TELEGRAM_CHAT_ID`, which is you.

**Their automatic alert.** The phone macro can call your server instead of Telegram, so the bot token stays on your laptop:
`https://<tunnel>/event/incoming-call?key=<ADD_KEY>&phone=<their number>&caller=<caller placeholder>`
The tunnel address changes each restart, so that macro needs updating each time. Sending straight to Telegram
(the way yours works) needs the bot token on their phone, so only do that for phones you trust.

## Part E: The real merge test

You need a friend who knows this is a test, because they will hear the Voice Shield announcement.

1. Your friend calls you normally. Answer.
2. Open the add link on your phone and press **Call me now**. (Use the link from Telegram, or the saved address.)
3. When Voice Shield rings in, choose **Hold and accept**. Your friend waits on hold for a few seconds.
4. Tap **Merge calls**. Now all three of you are on one call.
5. Your friend talks. Watch the dashboard and Telegram for the verdict.

Things to look for: does merging work on your SIM plan (it depends on the carrier), and does the verdict hold up
when both voices are in the audio.

## Part F: The alert on every incoming call (Android)

The server already has the address for this: `/event/incoming-call`. A phone automation app can call it whenever
a call comes in.

1. Install an automation app such as MacroDroid (or Tasker, which is paid).
2. Make a rule: **Trigger** is "Incoming call" (any number). **Action** is an HTTP GET request to
   `https://<your tunnel>/event/incoming-call?key=<ADD_KEY>&caller=<the app's caller-number variable>`.
3. Test it by having someone call you. A Telegram message should arrive while the phone rings.

I could not check the free limits or exact menu names of these apps. Check them in the app.
On iPhone I do not believe an automation can run when a call comes in, so use the Telegram link or the add page
saved on the home screen.

## Part G: Hackathon day

- The server only needs one change for DetectifAI: fill in `DetectifAIDetector.score` in `app/detectors.py`
  and set `DETECTOR=detectifai`. Share the API documentation and I will write it.
- The Hugging Face detector gave unreliable scores on real voices (it flipped between 0 and 1). Use it only for
  testing the plumbing.
- Rule 5.1 of the Unclone rule book says all development for the hackathon must happen on 16 and 17 October.
  Code written before then cannot be presented as hackathon work. Treat this project as your own major project and
  practice, and write the hackathon version fresh.
- Rule 5.4 says anything shown as live must really be live. Never show the mock detector as a real result.

## Safety and consent

- Voice Shield says a line when it joins ("checking this call for A I voices"). Keep it. Do not remove it.
- Test only with people who know. Do not listen in on calls without telling the other person.
- The link in the Telegram message contains your `ADD_KEY`. Do not forward the message.
