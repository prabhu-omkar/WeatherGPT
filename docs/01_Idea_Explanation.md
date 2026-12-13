# 01 — Idea Explanation: WeatherGPT

## 1. The problem

Weather information in India is abundant but hard to use:

1. **Forecasts are numbers, not answers.** Apps show "70% PoP, 28°C, 18 km/h SW". Most people want to know *"Should I carry an umbrella to college at 5 PM?"* or *"Can I spray pesticide on my field tomorrow?"*
2. **Alerts are scattered and hard to read.** IMD district warnings, NDMA Sachet CAP alerts, state disaster authority messages and nowcasts each live in a different place and use different formats and colour codes. Few people know what an "Orange alert" actually asks them to do.
3. **Generic AI chatbots hallucinate weather.** An LLM asked about tomorrow's weather either refuses or invents a plausible answer. For safety-critical information like cyclones, heavy rain and heatwaves, an invented answer is dangerous.
4. **Maps are either toys or professional tools.** Consumer apps show flat icons. Professional tools like Windy are powerful but intimidating. Nothing *explains* what you're seeing.
5. **Forecasts can't see the ground.** A model may say "light rain" while the street is flooding. Nothing ties the forecast to what people can actually see at that moment.
6. **People don't understand weather.** Terms like *western disturbance*, *depression in the Bay of Bengal* or *monsoon onset* appear in the news every week, but nobody explains them visually.

## 2. The idea in one paragraph

**WeatherGPT** is a conversational weather assistant grounded entirely in reliable, auto-refreshed data from IMD, NDMA Sachet and global numerical weather models. Every answer is explained in plain language, carries a citation, and is shown on a cinematic 3D map that flies to the place you asked about and renders the weather realistically. Real-time citizen photos add ground truth, and a built-in Weather Academy teaches the science through interactive visual lessons tied to live events.

## 3. Who it is for

| Persona | Example question | What they need |
|---|---|---|
| **Student / commuter** (Priya, Bengaluru) | "Will it rain when I leave college at 5?" | Hour-level, location-specific, a one-line answer |
| **Farmer** (Ramesh, Dharwad) | "Is it safe to spray tomorrow morning? When will the next rain come?" | Rain timing, wind speed, advice in Kannada or Hindi, voice input |
| **Traveller** (Arjun, planning a Coorg trip) | "How will the weather be in Coorg this weekend? Any landslide alerts?" | Multi-day forecast, alerts along the route |
| **Coastal resident / fisherman** (Mangaluru) | "Is there a cyclone warning? Can boats go out?" | Official alerts, sea conditions, urgency |
| **Curious learner** | "What is a cyclone and why does it spin?" | Visual explanation, a course |
| **Hackathon judge** | "Show me Chennai during a cyclone" | Wow factor, correctness, clear architecture |

## 4. How it works, phase by phase

### Phase 1 — Grounded Brain (auto-indexing knowledge base + chatbot)

**What the user sees:** a chat window. They ask any weather question about any place in India (or the world). The assistant:

- works out the **place** ("Manipal", "near MG Road", "my location") and the **time** ("tomorrow evening", "this weekend")
- fetches the exact forecast records, active alerts and relevant bulletins from *our own* data store
- answers in plain language, adapting to the persona: *"Yes, carry an umbrella. Light to moderate rain is likely between 4 and 7 PM (about 70% chance), heaviest around 5:30."*
- shows **citations** for every answer: *"Source: Open-Meteo ECMWF IFS run 06 UTC, 29 Oct · IMD district warning, Udupi."*
- **refuses to guess.** If the data doesn't cover the question (for example, 3 weeks ahead), it says so instead of inventing an answer.
- shows active **alerts** for the location as a coloured banner (Green, Yellow, Orange, Red) with "what to do" guidance.

**What happens behind the scenes:**

- A **scheduler** runs automatically:
  - Every hour, it pulls forecasts for a grid of Indian districts and major cities (and any location a user asks about) from a weather API.
  - Every 5–10 minutes, it pulls official alerts from the NDMA Sachet CAP feeds.
  - Several times a day, it pulls text bulletins and warnings (IMD).
- New data is **normalised** (same units, same location IDs), stored in a time-series database, and the text parts are chunked and embedded into a vector index. Old forecast runs are versioned and expired. This is the **auto-indexing RAG**: nobody uploads anything by hand, and the knowledge base refreshes itself daily (in practice, hourly).
- The LLM doesn't "know" the weather. It has **tools** (`get_forecast`, `get_alerts`, `search_bulletins`, `geocode`) and must answer from what those tools return.

> **Why hybrid and not "pure RAG"?** Forecasts are tables of numbers indexed by place and time. Vector search finds *similar* text, not *the row for Udupi at 17:00 tomorrow*, so a pure vector RAG gives wrong numbers. The rule "answer only from our data" still holds; we just use the right retriever for each kind of data.

### Phase 2 — Living Map (cinematic 3D weather visualisation)

**What the user sees:** the screen splits. Chat on the left (about 35%), a **3D globe** on the right (about 65%) that starts on India.

- Ask about Shimla and the camera **flies** from the India overview down into the Himalayan terrain at Shimla, tilting to show the mountains in 3D. This is a "news weather studio" move, not a flat zoom.
- The weather is rendered **realistically at that place**:
  - **Rain:** a particle rain effect in the 3D scene, plus a precipitation radar overlay
  - **Snow:** a snowfall effect in the high Himalaya
  - **Fog / haze / smog:** volumetric fog density tied to visibility and AQI (Delhi in winter)
  - **Clouds:** a cloud cover layer or volumetric clouds over the area
  - **Wind:** animated flowing wind particles (Windy-style streamlines) coloured by speed
  - **Temperature / heat:** a smooth heatmap layer for heatwave questions
  - **Day/night and sky:** the sun position and atmosphere match the local time asked about
  - **Cyclones:** the track cone, wind field and rain bands over the Bay of Bengal or Arabian Sea
- Map **cards** pop up on the location: current conditions, an hourly strip and an alert badge.
- A **timeline scrubber** at the bottom plays the forecast forward (now to +72 h) so the rain moves across the map.
- The chat and map are **two-way**: clicking a place on the map asks the bot about it, and the bot's answer drives the map.

**How the chat controls the map:** along with the text answer, the LLM emits a structured **map action** (for example `{flyTo: Shimla, zoom: 11, pitch: 60, layers: [snow, temperature], time: tomorrow 06:00}`). The frontend executes it. The visual therefore always matches the data the answer came from.

**Realism approach:** real 3D terrain (elevation data) and satellite imagery give the geographical look seen in news broadcasts. Built-in rain, snow and fog effects come from the 3D map engine, with custom WebGL layers for wind and clouds. Cinematic camera paths finish the effect. Real broadcasters use game engines like Unreal; we get about 80% of that look in the browser.

### Phase 3 — Ground Truth (real-time citizen photos)

**What the user sees:**

- An **"Upload what you see"** button. A user in Mangaluru snaps the sky or street during heavy rain and uploads it. The location comes from GPS/EXIF or a pin on the map, and the time is recorded.
- Later, when someone asks *"How's the rain in Mangaluru right now?"*, the answer includes the forecast **plus a strip of recent photos from that area** (for example, "3 photos in the last 2 hours within 5 km").
- Photos appear as **pins on the 3D map**. Clicking one opens it.

**What happens behind the scenes:**

- **Verification:** a vision model checks that the photo is actually outdoor weather and labels it (rain, flooding, clear, fog, hail and so on). It cross-checks against the forecast and radar for that place and time and assigns a **trust score**. A sunny photo during a radar-confirmed downpour gets flagged.
- **Safety and privacy:** NSFW and off-topic filtering, automatic **face and number-plate blurring**, EXIF stripped before storage, and coarse location shown publicly (to about 1 km).
- **Freshness:** photos show as "live" for a few hours and then move to history. Weather photos older than that are misleading.
- **Retrieval:** photo labels and captions are indexed by location and time, so the chatbot can retrieve them like any other source and mention them: *"2 people near Kankanady reported waterlogging 40 minutes ago."*
- This also creates a **crowdsourced nowcast signal**: many "heavy rain" photos in an area where the forecast didn't expect rain is itself worth surfacing.

### Phase 4 — Weather Academy (visual course)

**What the user sees:** a "Learn" section structured like a short course:

- **Modules**, for example: *Basics (air pressure, humidity, clouds) → Indian Monsoon → Thunderstorms & Lightning → Cyclones → Western Disturbances → Heatwaves → Fog & Smog → El Niño / La Niña → Reading a Forecast & Alerts*.
- Each **lesson** is a short interactive 3D or animated scene, reusing the Phase-2 map engine. For example, the monsoon lesson shows the sea-breeze and pressure-gradient animation over the real Indian subcontinent, with narration and captions. After that comes a "Try it" interaction (drag a slider for sea temperature and watch the cyclone strengthen) and a short quiz.
- **Progress tracking**, badges, and a certificate-style completion page.
- **"Learn from today":** when a live event is happening (a depression in the Bay of Bengal, say), the Academy shows *"There's a cyclone forming right now. Learn how cyclones work, using today's real data."* The chatbot links to lessons too: if a user asks "what's a western disturbance?", the answer ends with "Watch the 2-minute lesson".
- **Ask the tutor:** the same grounded chatbot answers follow-up questions inside lessons, using the curriculum content as its knowledge base.

## 5. What makes it different

| Typical weather app / chatbot | WeatherGPT |
|---|---|
| Numbers and icons | Plain-language explanations tuned to the user's situation |
| LLM may hallucinate | Every answer is grounded in and cites verified data, and the bot refuses when it has no data |
| Alerts hidden in a separate tab | Official CAP/IMD alerts surfaced automatically, with "what to do" |
| Flat 2D map | Cinematic 3D terrain with realistic rain, snow, fog, wind and clouds driven by the answer |
| Forecast only | Forecast plus verified live citizen photos (ground truth) |
| No learning | A built-in visual course tied to live events |
| English only | Multilingual (English, Hindi, Kannada and more) with voice input (stretch) |

## 6. Example end-to-end interaction

> **User:** I'm going from Bengaluru to Coorg on Saturday morning. Anything I should worry about?
>
> **WeatherGPT:** Mostly fine, with one caution. Bengaluru should be dry and cloudy on Saturday morning (21–24°C). Coorg (Madikeri) has **moderate to heavy rain likely from late morning** (about 80% chance, 15–25 mm). There's also an **IMD Yellow alert for Kodagu district** for heavy rain on Saturday. Ghat sections can be slippery and landslide-prone in heavy rain, so try to cross before noon and check for road updates.
> *Sources: ECMWF IFS via Open-Meteo, run 00 UTC 29 Oct · IMD district warning, Kodagu, issued 29 Oct 13:00 IST · Sachet CAP alert #…*
> 📸 *2 photos from Madikeri in the last 3 hours show light drizzle.*
> 🎓 *Why does the Western Ghats get so much rain? → Lesson: Orographic Rainfall*
>
> **Map:** flies from Bengaluru along the route to Madikeri, tilts to show the Western Ghats in 3D, starts the rain effect, shows the yellow district polygon, and the timeline is set to Saturday 10:00.

## 7. Why this fits the problem statement

| PS requirement | How WeatherGPT meets it |
|---|---|
| *Conversational application* | Chat-first UI, natural-language understanding of place and time, follow-ups, optional voice |
| *Explains weather forecasts* | Plain-language explanations, persona-aware advice, visual explanation on the map, Academy lessons |
| *Answers location-specific questions* | Geocoding down to locality, district-grid forecasts, map fly-to, local citizen photos |
| *Presents relevant alerts* | Live NDMA Sachet CAP and IMD warnings, matched to the user's location by polygon, colour-coded with actions |
| *Using reliable weather data* | Official Indian sources plus global NWP models, grounded answers, citations, refusal when no data, versioned forecast runs |
