# Luran FAQ (Tenant Version)

Short answers to the questions tenants ask most. Each answer points to the detailed guide in this knowledge base. If a detailed guide and this FAQ ever differ, the detailed guide is more complete.

## About Luran

### What is Luran?
Luran is a customer support platform for businesses that talk to customers in chat. It combines:
- AI answers from your knowledge base
- an Offerings catalog the AI quotes prices and availability from
- guided flows for repeatable requests
- automation actions that let the AI look things up or act in your own systems
- a Sales Agent that captures and scores leads, books meetings and builds quotes
- human handoff when a person is needed, with an Android Agent App for your team
- a Website Auditor that scans your site and proposes knowledge entries

Customers reach you on the website chat widget, on your own WhatsApp number, and through the Luran customer app.

### Who is Luran for?
Small sellers and service businesses that answer customer questions in chat, starting in Nigeria. Businesses outside Nigeria can pay in US dollars.

### What can Luran NOT do?
- It does not message customers first on WhatsApp and does not send broadcast or bulk WhatsApp messages.
- It has no checkout, payment links or order records. Offerings is a list the AI quotes from.
- The AI does not invent prices, policies or promises. When it does not know, it asks a question or offers your team.
- It does not act in your systems unless you created and switched on an automation action for it.
- It does not read voice notes, videos, documents or stickers on WhatsApp.

## Getting started

### How fast can I get started?
The three things that matter are adding knowledge, putting the chat on your website and sending one test message. The Overview page in your dashboard shows a checklist for exactly these. See getting_started_walkthrough.txt.

### How do I sign up?
Open the sign-up page ("Create your company"), enter a company handle, display name, admin name and admin email, and choose "Create company account". There is no password field at sign-up. After you confirm your email, Luran sends a temporary password. At first sign-in you set your own password of at least 8 characters.

### How long is the trial and what does it include?
The Trial is free and lasts 30 days in total from sign-up. It includes 100 conversations, 2 knowledge sources, 10 MB of knowledge storage, 1 team member, 1 flow, 2 automation actions, 1 WhatsApp number, up to 25 Offerings items, 2 website audits and the AI chat widget. See subscription_plans_and_pricing.txt for the full list.

### Why is the AI not replying?
The most common reason is that "Who answers first" is still Human only. New workspaces start there. Change it in Settings > AI Configuration to AI first or AI with human handoff. Also check that you have at least one Active knowledge source. A banner called "AI is not answering yet" on Overview, Widget and Knowledge tells you which of these is the cause. See ai_support_operations_playbook.txt.

### Where is everything in the dashboard?
See dashboard_navigation_user_journey.txt for every menu, page and Settings tab, and which role sees what.

## Knowledge base

### What files can I upload to the Knowledge Base?
`.txt`, `.md`, `.pdf` and `.docx`, up to 10 MB per file. On Lite and above you can also add a web page address (URL scraping). See file_upload_and_storage_limits.txt.

### What happens after I upload a file?
The text is read, split and indexed in the background. The source shows Processing, then Active when it is ready. If it fails it shows Failed with a reason.

### What is "Write with AI"?
A third tab on the Upload knowledge page, next to "File upload" and "URL scraping". An AI interviewer asks you short questions about your business and writes a draft knowledge document. You review and edit the draft, then save it as a normal knowledge source. It is for Tenant Admins. Monthly message limits are Trial 40, Lite 100, Professional 300, Growth 600, Enterprise not limited by the plan. A draft rewrite costs 3 messages. See knowledge_writer_guide.txt.

### What is the Website Auditor?
A tool that scans your website and gives an AI Readiness Score, a ranked list of gaps and proposed knowledge entries you can review and import. There is a free public tool at luranai.com/auditor (3 scans a day per visitor, 10 pages per scan) and the Website Auditor in your dashboard under Grow. Dashboard limits by plan: Trial 2 audits a month of up to 20 pages, Lite 5 and 100, Professional 15 and 500, Growth 30 and 500. See website_auditor_guide.txt.

### How does the AI answer questions?
From your knowledge base and your Offerings list. If the answer is not there, it asks a clarifying question or offers your team, depending on your AI settings.

## Chat widget

### How do I add the widget to my website?
Open Widget > Installation, choose "Copy code", replace the public key placeholder with your own public key (it starts with `pk_live_`), and paste the snippet before the closing body tag on every page where the chat should appear.

```html
<script src="https://cdn.luranai.com/widget/v1/widget.js"></script>
<script>
  Luran.init({
    tenantId: 'YOUR_TENANT_ID',
    apiKey: 'YOUR_PUBLIC_API_KEY_HERE'
  });
</script>
```

Use your public key only. See widget_integration_guide.txt.

### Is there a different snippet for WordPress, Shopify, React or Next.js?
No. One snippet works everywhere you can add custom code before the closing body tag.

### Why is widget setup failing?
Common causes: wrong tenant ID, wrong public key, a key from a different workspace, a key that does not start with `pk_live_`, the script not loading (for example blocked by your site's Content Security Policy), knowledge still Processing, a plan limit reached, or an inactive subscription. See widget_integration_guide.txt and troubleshooting_guide.txt.

### Do I need to do anything about CORS?
No, unless you build a custom integration. See cors_configuration_guide.txt.

## Customers and chat

### Can customers talk to a person?
Yes. A chat can be handed to a person by a flow, by the AI, or when the customer asks. Luran creates a ticket and alerts your team. They can reply from the dashboard or the Luran Agent App. See tickets_and_inbox_guide.txt.

### What if nobody takes the chat?
After the wait (90 seconds by default) the ticket is marked Missed and the customer sees a message that your team will reply in the chat. A Missed ticket can still be taken over later.

### Can the AI read photos customers send?
Yes, on web chat and WhatsApp. When a photo is sent for an item, the AI looks for a listed item that fits, going by your item names and details, not your item photos. When unsure it asks the customer or offers your team.

### Can customers send screen recordings?
Yes, on Trial, Professional, Growth and Enterprise. Not on Lite. A recording can be up to 60 seconds. The chat goes to your team and the AI does not watch the video. Recordings are deleted 30 days after upload.

### What do customers see in the chat?
See customer_chat_features.txt: photos, screen recording, presence, ratings, quotes and reply-to.

### Can customers rate the chat?
Yes. When an agent resolves a chat, the customer is asked to rate it from 1 to 5. The ratings breakdown and CSV export are on Trial, Professional, Growth and Enterprise, not on Lite.

## Flows, automation and Offerings

### Can I still use flows?
Yes. Flows are fixed paths, such as menus and troubleshooting. If no flow handles a request, the chat can continue with the AI. Plan limits: Trial 1 flow, Lite 3, Professional 10, Growth 25, Enterprise not limited by the plan. See flows_support_team_workflow_guide.txt.

### What is Automation?
Automation lets Luran act in your own systems during a chat, through an automation action: one reusable call to your API. The AI can use an action in chat and a flow can use it in a step. You find it under Build > Automation. Actions per plan: Trial 2, Lite 2, Professional 15, Growth 40. Lookup chains (the AI finds a record first, then runs the main action) are on Professional, Growth and Enterprise. See automations_and_ai_actions_guide.txt.

### What are approvals?
Sensitive actions can require your approval before they run. See automations_and_ai_actions_guide.txt for how approvals work.

### What is Offerings?
Your catalog of products and services. You list prices and availability, and the AI quotes from the list on web chat and WhatsApp. Items per plan: Trial 25, Lite 100, Professional 500, Growth 2,000. See offerings_catalog_guide.txt.

## Channels

### Can I use WhatsApp?
Yes. WhatsApp is on every plan. Link your own number from the WhatsApp page. The AI replies to customers who message you first, and you can switch the AI off for any number. Numbers per plan: Trial 1, Lite 1, Professional 2, Growth 5, Enterprise custom. See whatsapp_channel_guide.txt.

### What is the Contacts Luran ignores list?
A list of contacts, such as friends and family, whom the AI never answers on a linked number. It holds up to 5,000 contacts per number. See whatsapp_channel_guide.txt.

### What happens when I reply from my own phone on WhatsApp?
The AI pauses on that chat for two hours.

### What is the Luran Agent App?
An Android app for your team. It alerts you full-screen when a chat needs a person. The first agent to tap takes over. You can chat live, send photos, resolve the chat and see your history. It is on Google Play. iOS is coming soon. See luran_agent_app_guide.txt.

### What is the Newsletter page?
Under Deploy > Newsletter you publish posts to your channel. Customers who follow your business see them in the Luran customer app and can get an email. See channels_and_posts_for_tenants.txt.

### What is the Luran customer app and Explore?
Customers can create a free Luran customer account to browse businesses in Explore, follow businesses, keep their conversations in one inbox and read channel posts. To appear in Explore, set your business category and location in Settings > Company Profile and choose to show your business in the public directory. Location is saved for discovery; it does not currently change the order in which businesses are shown. See customer_app_and_explore_guide.txt.

## Sales

### What does the Sales Agent do?
It spots buying interest in chat, asks your qualification questions, creates and scores a lead, alerts you when a lead is ready, offers meeting booking and builds a quote. Quotes and meeting booking are not included on Lite. See sales_agent_and_leads_guide.txt.

## Plans, conversations and billing

### What are the plans?
Trial, Lite, Professional, Growth and Enterprise.

### What does it cost?
In naira: Lite NGN 15,000 a month (NGN 150,000 a year), Professional NGN 40,000 (NGN 400,000), Growth NGN 80,000 (NGN 800,000). In US dollars: Lite USD 15 (USD 150 a year), Professional USD 40 (USD 400), Growth USD 70 (USD 700). Enterprise is arranged with our team. On every paid plan the yearly price is 10 times the monthly price. Confirm the latest prices on the Pricing page. See subscription_plans_and_pricing.txt and usd_pricing_and_international_billing.txt.

### What counts as a conversation?
A conversation is one continuous exchange between a customer and your AI or team, from their first message until they have been quiet for 6 hours. It is not counted per message: one conversation can hold any number of messages, images and replies. If the same customer comes back within 6 hours it is still the same conversation; after 6 hours it is a new one. A conversation handed to a human agent stays one conversation until it is resolved. Conversations are counted per calendar month (UTC) and the count resets on the 1st. WhatsApp follows the same rule per chat.

### How many conversations does each plan include?
Trial 100, Lite 1,000, Professional 5,000, Growth 10,000 a month. Enterprise is custom, from 10,001.

### What happens when I reach a limit?
Actions that need more than your plan allows are blocked with a message, and you can upgrade or free up room. Monthly conversation limits refuse new conversations until the 1st. See subscription_plans_and_pricing.txt.

### Can I pay in naira or US dollars?
Yes. Naira payments go through Paystack and US dollar payments through Flutterwave. See billing_and_payments.txt.

### What happens when the trial or subscription ends?
Protected features stop until you subscribe again. Open Settings > Subscription.

### How do I cancel my subscription?
A Tenant Admin opens Settings > Subscription and chooses Cancel subscription. Your plan stays active until the end of the billing period. No refund is issued.

## Team and account

### Who can invite team members?
Only a Tenant Admin. Invite people as Support Agent or Viewer. Your plan sets the total number of team members, and you count as one: Trial 1, Lite 3, Professional 10, Growth 20, Enterprise not limited by the plan. See team_and_roles_guide.txt.

### How do I delete my account?
Open Settings > Delete Account. Deletion starts a 30-day grace period. You can cancel before it ends, using the link in your confirmation email. After that, your data is deleted for good. See account_deletion_guide.txt.

### Is my data safe and separate from other businesses?
Each business's data is kept separate. See security_privacy_and_data_handling.txt.

### Is there a referral program?
Yes, for marketers and partners, by invitation. A marketer earns a one-time commission when a company they referred makes its first payment. See referral_program_guide.txt.

### Are there video guides?
Yes, eight, on the Luran AI YouTube channel. See video_tutorials_index.txt.

### Where do I find the Privacy Policy and Terms?
At https://www.luranai.com/privacy and https://www.luranai.com/terms.
