# Luran FAQ (Tenant Version)

## 1) What is Luran?
Luran is a customer support platform for businesses that talk to customers in chat. It combines:
- AI answers from your knowledge base
- an Offerings catalog the AI quotes prices from
- guided flows for repeatable requests
- human handoff when a person is needed

Customers reach you on the website widget and on your own WhatsApp number.

## 2) How fast can I get started?
Most teams can set up in a short time:
1. Create your account and verify your email
2. Upload knowledge files
3. Set who answers first (new workspaces start with Human only)
4. Set up the widget and paste the snippet on your website

The Overview page in your dashboard shows a getting-started checklist.

## 3) What files can I upload to the Knowledge Base?
- `.txt`, `.md`, `.pdf` and `.docx`
- Up to `10 MB` per file
- On Lite and above you can also add a webpage address (URL scraping)

## 4) What happens after I upload a file?
Uploads are processed in the background. The text is read, split and indexed. The source shows Processing, then Active when it is ready. If it fails, it shows Failed with the reason.

## 5) How does the AI answer questions?
The AI answers from your knowledge base and your Offerings list. If the answer is not there, it asks a clarifying question or offers your team, depending on your AI settings.

## 6) Why is the AI not replying?
The most common reason is that "Who answers first" is still Human only. New workspaces start there. Change it in Settings > AI Configuration to AI first or AI with human handoff. Also check that you have at least one Active knowledge source.

## 7) Can I still use flows?
Yes. Flows are for fixed paths, such as menus and troubleshooting. If no flow handles a request, the chat can continue with the AI. Flows work from the Lite plan.

## 8) Can customers talk to a person?
Yes. A chat can be handed to a person by a flow, by the AI, or when the customer asks. A ticket is created and your agents are alerted. They can reply from the dashboard or the Luran Agent App.

## 9) How do I add the widget to my website?
Open Widget > Installation, copy the snippet and paste it before the closing body tag. Use your public key (`pk_live_...`) only.

```html
<script src="https://cdn.luranai.com/widget/v1/widget.js"></script>
<script>
  Luran.init({
    tenantId: 'YOUR_TENANT_ID',
    apiKey: 'YOUR_PUBLIC_API_KEY_HERE'
  });
</script>
```

## 10) Why is widget setup failing?
Common causes:
- wrong tenant ID
- wrong public API key
- the API key belongs to a different tenant
- the script did not load
- knowledge still Processing
- a plan limit was reached
- the subscription is inactive

## 11) What are the plans?
Trial, Lite, Professional, Growth and Enterprise.

## 12) How long is the trial?
The trial is free and lasts 30 days from signup.

## 13) What happens when the trial or subscription ends?
Protected features stop until you subscribe again. Open Settings > Subscription.

## 14) What does it cost?
In naira:
- Lite: NGN 15,000 per month
- Professional: NGN 40,000 per month
- Growth: NGN 80,000 per month
- Enterprise: arranged with our team

The yearly price is 10 times the monthly price. Confirm the latest prices on the Pricing page.

## 15) Why can an upload fail with a limit error?
Limits depend on your plan: knowledge storage in MB and the number of sources. Delete sources you do not need, or move to a plan with a higher limit.

## 16) Can I run more than one flow?
Yes, up to your plan's limit: Lite 3, Professional 10, Growth 25, Enterprise unlimited.

## 17) What is Offerings?
Offerings is your catalog of products and services. You list prices and availability, and the AI quotes from the list on web chat and WhatsApp. It has no checkout, payment links or order records.

## 18) What counts as a conversation?
A conversation is one continuous exchange between a customer and your AI or team, from their first message until they have been quiet for 6 hours. It is not counted per message: one conversation can hold any number of messages, images and replies. If the same customer comes back within 6 hours it is still the same conversation; after 6 hours it is a new one. A conversation handed to a human agent stays one conversation until it is resolved. Conversations are counted per calendar month (UTC) and the count resets on the 1st. WhatsApp follows the same rule per chat.

## 19) How many conversations does each plan include?
Trial 100, Lite 1,000, Professional 5,000, Growth 10,000 a month. Enterprise is custom, from 10,001.

## 20) Can I use WhatsApp?
Yes. WhatsApp is on every plan. Link your own number from the WhatsApp page in your dashboard. The AI replies to customers who message you first. You can switch the AI off for any number. Plans include these numbers: Trial 1, Lite 1, Professional 2, Growth 5, Enterprise custom.

## 21) Does the AI message my customers first on WhatsApp?
No. It replies to customers who message your number first. It does not send broadcast or bulk messages.

## 22) Can the AI read photos customers send?
Yes. On web chat and on WhatsApp the AI can read a customer's photo. If a photo is sent for an item, the AI looks for a listed item that fits, going by your item names and details, not your item photos. When it is not sure, it asks the customer or offers your team.

## 23) What is the Luran Agent App?
An Android app for your team. It alerts you full-screen when a chat needs a person. The first agent to tap takes over. You can chat live, send photos, resolve the chat and see your history. It is on Google Play. iOS coming soon.

## 24) What does the Sales Agent do?
It spots buying interest in chat, asks your qualification questions, creates and scores a lead, alerts you when a lead is ready, offers meeting booking and builds a quote. Quotes and meeting booking are not included on Lite.

## 25) Can customers send screen recordings?
Yes, on Trial, Professional, Growth and Enterprise. Not on Lite. A customer can attach a recording of up to 60 seconds. The chat goes to your team and the AI does not watch the video. Recordings are deleted 30 days after upload.

## 26) Who can invite team members?
Only a Tenant Admin. Invite people as Support Agent or Viewer. Your plan sets the total number of team members, and you count as one: Trial 1, Lite 3, Professional 10, Growth 20, Enterprise unlimited. You can invite that number minus the people who already have an active account.

## 27) How do I cancel my subscription?
A Tenant Admin opens Settings > Subscription and chooses Cancel subscription. Your plan stays active until the end of the billing period. No refund is issued.

## 28) How do I delete my account?
Open Settings > Delete Account. Deletion starts a 30-day grace period. You can cancel before it ends, using the link in your confirmation email. After that, your data is deleted for good.

## 29) Where do I find the Privacy Policy and Terms?
At https://www.luranai.com/privacy and https://www.luranai.com/terms.
