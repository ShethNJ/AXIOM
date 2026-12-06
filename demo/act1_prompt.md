# Demo act 1: the question for a general chat model

Paste everything between the two `=====` lines, unchanged, into a fresh chat (ChatGPT, Gemini or similar) with no
system prompt, no custom instructions, no memory and no file uploads. Then save the reply word for word in
`demo/act1_cached.json` (`answer`), with the exact model name shown in the UI (`model`) and the date (`date`).
Do not edit, shorten or "fix" the answer. Never write an answer yourself.

The content is the synthetic Project Alpha data (`demo/project_alpha/docs/`), retold the way a site manager would.
All companies are fictional.

=====
I'm the GC project manager on a data center job (Project Alpha). Today is Monday 7 December 2026. The owner says Hall 2 must be energized and commissioned no later than 12 March 2027 — that date is fixed.

Here's where things stand, from the latest emails (all durations are calendar days):

- 480 V switchgear (Northbridge Switchgear): the engineer of record needs 10 days to review the shop drawings and 7 days to review the breaker coordination study; neither review can start before today. Northbridge only starts fabrication once both are approved. Fabrication is 8 weeks (56 days), then a 5-day factory acceptance test, then 14 days road freight to site. Our electrical sub needs 10 days to install and terminate it.
- 2.5 MVA pad-mount transformer (Kestrel Transformers): 7-day engineer review starting today, then 60 days to build, 12 days transit, 6 days to set and terminate. No expedite available.
- UPS (Halden Power Systems): submittal already approved, manufacturing started today and takes 30 days, then 20 days sea/road freight, then 8 days to install.
- Busway, cable tray, lighting, fire alarm, BMS and the standby generator: 5–7 day reviews, then their own fabrication/installation (busway 25 days fab + 6 install, tray 15, lighting 10, fire alarm 12, BMS integration 10, generator 40 days manufacturing + 5 to set).
- Energization and commissioning of Hall 2 takes 7 days and can only start when everything above is installed.

Offers on the table:
1. Halden: air-freight the UPS for $40,000, saves 12 days in transit. Booking must be confirmed by 17 December 2026.
2. Northbridge: factory overtime, 5 days off switchgear fabrication, $18,000.
3. Northbridge: air-freight the switchgear, saves 9 days in transit, $26,000. Booking must be confirmed by 17 December 2026.
4. Electrical sub: second switchgear install crew, 3 days off the install, $9,000.
5. Engineer of record: expedited shop drawing review, 6 days instead of 10, $2,500.
6. Engineer of record: expedited coordination study review, 4 days instead of 7, $1,500.

We're about a week late on Hall 2 energization. Which of these options should we buy?
=====
