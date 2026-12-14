# Security and Hardning Notes

Scope: FastAPI + Firebase (Auth + Firestore) + Discogs API backend + Vue Frontends

### App Check
Started with a manual implementation of recaptcha, with an endpoint to check the token from the frontend. The endpoint needed no login and called a paid service and was only called when the frontend called it (during signup workflows). Not great.

Replaced it with Firebase App Check. It checks for an AppCheck header on almost every route (except health) and ensures app check tokens are verified.

### Request and Response Models
Added specific request and response models for each API request, ensuring the data coming in and leaving the API was deliberate, instead of trying to make one or two models flexible by adding default values and whatnot. Additionally, response models now only return data relevant to the frontend, skipping things like discogs IDs, internal flags, etc. Pydantic automatically handles stripping away these fields as long as a return type is specified.

Along with this, I also added a general validation exception handler. Pydantic shows some internals of the app when a request input doesn't match the request model. These implementation details don't need to reach the end user. Now a generic error goes out while the specific input errors are logged in the backend.

### Rate Limiting
`slowapi` was put on but turns out, it didn't quite work.

Firstly, Client IP behind Cloud Run would make it so all users share the rate limit. More importantly, `X-Forwarded-For` is spoofable and lets a client send a fake header.

Discogs has its own rate limit of 60 requests per minute shared across the entire app.

Added a per-user limit based on the firebase uid. This would remove the need for the app-wide per-IP limit. Added the 10/minute requests to the Discogs-backed routes and 30/minute on some of the heavy read ones. Additionally, added a shared limiter for discogs endpoints plus create vinyl endpoint so we stay under Discogs' own limit between all users.

Also, turns out the app-wide limit was broken anyway due to new incompatibility between `slowapi` and the latest FastAPI. Something about `slowapi` not being able to scan `app.routes` to get each route. So until that's fixed, the individual decorators are good enough.

Decorators are appied bottom up. Individual limits should be placed below shared limits so they get hit first and don't exhause the shared limit if the individual ones are out. Limits were also being counted per-URL and not per-endpoint. Fixing both meant one tester could not easily lock everyone else out of search and adding records.

### Content Limit Checks

The API was vulnerable to crashing by a single huge request from a non-logged in user. Dependencies don't run until the request body has loaded in already. Parsing a massive load can massively increase the load on the API. A middleware was added to reject these first.

### Image Fetch

There were a few missing/bad practices. `urllib.request` will fetch any URL, like file, ftp or http and follow redirect. This opens it to SSRF risks. There's also no size cap on the response, or decompression size checks. CPU costs can also be high for a full-sized image check.

Solutions:
- Allow only https://i.discogs.com
- use httpx.stream() with a 5 MB cap on the data. httpx also doesn't follow redirects
- Check image width and height on image open, and then turn image to thumbnail before sampling
- Use BytesIO instead of the temp file

### Issues found

#### Event-loop blocking
- Lots of endpoints blocked the event loop via async-await, and don't need to, including urllib, PIL, and sync Firestore, freezing every other request on the worker.

#### Memory DoS in `n_sides`:
- Update vinyl endpoint accepts a numerical value for `n_sides`
- Later when a vinyl is "played", the number is turned into an array
- A massive number could exhaust memory

**Fix**: Add a limit to the int in the pydantic model

#### No input validation
- No length limits on strings or arrays
- Firestore docs are capped at 1 MiB. Big strings could cause failures

**Fix**: add string max lengths, hex regex and sides array max

#### Discogs URL injections

- Search term passed in by a user was directly passed to discogs url raw
- Discogs Release and Album endpoints accept path param strings
- Someone could pass something like `../releases` or `../database/search?q=x` and get access to other routes
- Similarly, on the frontend, term was directly injected as a query params. Terms with `&` would break

**Fix**: Always use the HTTP client's or Axios' `params`

#### Secret leaks into logs

- A failed settings validation (missing/invalid setting) printed the entire settings input
- SecretStr hides after validation; before that they are raw

**Fix**: Added `hide_input_in_errors` to the settings config

#### Discogs endpoint shared limits

- Discogs applies a general 60/minute request limit on my API key
- Discogs Endpoints are shared between users, so multiple can drain the Discogs limits while staying well under their own

**Fix**: Added a `shared_limit` to slowapi's limiter, scoped to the discogs endpoints

#### Guest Upgrades could get stuck

- Firebase was updated first, then the API. A failed API update put the user in an unrecoverable state

**Fix**: Added an `upgrade_guest` call so a guest that signed up but doesn't have their email in the database get their database record updated.

## Important Lessons

- Request and Response models so the users only get the data they need/are allowed to see
- Input validation and bounds: lengths, ranges, sizes, formats. Also validate the entire body's content length before parsing.
- Never build URLs from raw user input directly
- Server-side fetches need allowlists, size caps, redirect protection, resource limits
- Rate limit by user ID when possible. Be aware of what the "client IP" could be for deployed apps
- Ensure shared limits get applied **after** individual limits, and limits are applied to the endpoint, not specific URLs.
- A general exception handler for input validation errors (pydantic otherwise shows implementation details)
