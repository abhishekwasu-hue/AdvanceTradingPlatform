Owner decision AI-KEY (14 Dec): the platform AI key is never available to users; every user uses their own AI key.
1. `ai_platform_key` stays OFF for every organisation except the owner's. Report its live state per organisation; turn it
   off wherever else it is on. New organisations never get it.
2. Verify that every AI feature (Analyze a chart, Chart reader, My method, AMW A1 read, Ask AI / copilot, strategist,
   option-chain Ask AI) works on the Basic plan with the user's OWN key (ai_one_key / BYOK). Note: the organisation-provider
   path returns the rules answer on Basic (feature_allowed "ai_features"), so check no feature depends on that path alone.
3. Where a user has no key, each AI button says plainly "Connect your own AI key" with a link to Settings › AI - never a
   silent rules answer.
4. Record it in DECISIONS (AI-KEY) and log any gap found as an owner question with a default.
Proof: a fresh Basic account with no key (message shown) and with its own key (each feature answers), phone screenshots.
