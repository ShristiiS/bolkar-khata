# Bolkar Khata

A voice-first bookkeeping app for kirana shopkeepers. The shopkeeper speaks one sentence in Hinglish or Hindi, and the app records it in the right ledger: sales, udhaar (credit), purchases from suppliers, expenses, returns and stock. Every entry can also be added, changed or deleted by hand, and a wrong entry can be undone.

## Run it (one command, no keys)

No API key, account or `.env` file is needed.

**What you need:** Docker Desktop, Google Chrome and an internet connection. Git is optional.

**Step 1. Install and start Docker Desktop**
Download it from https://www.docker.com/products/docker-desktop/, install it, and open it. Wait until it shows **Engine running**.

**Step 2. Get the code**, in either of these ways:

- With Git:
  ```
  git clone https://github.com/ShristiiS/bolkar-khata.git
  cd bolkar-khata
  ```
- Without Git: on the GitHub page click **Code → Download ZIP**, unzip it, and open a terminal (PowerShell on Windows, Terminal on Mac) inside the unzipped `bolkar-khata` folder.

**Step 3. Start the app**
```
docker compose up --build
```
The first time, this takes 2 to 3 minutes. It is ready when you see `Uvicorn running on http://0.0.0.0:3000`. Keep this window open.

**Step 4. Open it in Chrome**
Go to **http://localhost:3000** in **Google Chrome**. When Chrome asks, click **Allow** for the microphone. The app starts with sample data, so you can try the sentences below right away.

**Step 5. Speak**
Tap the big mic on the home page (or the green mic on any tab) and say a sentence. The **हिं** button at the top switches the app, and the speech language, between Hinglish and Hindi.

**To stop:** press `Ctrl + C` in the terminal, or run `docker compose down`. Your entries are kept; `docker compose up` starts it again.

**To start again with fresh sample data:** run `docker compose down`, delete the `data` folder inside `bolkar-khata`, and run `docker compose up --build`.

## Where to speak

The mic is everywhere, so the shopkeeper can record from wherever they are comfortable:

- **Bolo (home page):** the big mic in the middle. Say anything (a sale, udhaar, purchase, return, expense or stock change) and the app works out which ledger it belongs to.
- **Every ledger tab** (Stock, Bikri, Wapas, Udhaar, Kharid, Kharcha) has its own green mic button. The entry is saved and shown right there on that tab.
- **A customer's or supplier's own page:** no need to say the name. "60 mile" on Gupta ji's page means Gupta ji.

You can also type the same sentence in the box instead of speaking.

## Sample data you start with

| Items | Stock | Cost | Selling price | Stock alert |
|---|---|---|---|---|
| Doodh (Amul 500ml) | 24 | ₹25 | ₹30 | 10 |
| Biscuit (Parle-G) | 40 | ₹10 | ₹15 | 30 |
| Chini 1kg | 260 | ₹42 | ₹48 | 20 |
| Atta 5kg | 12 | ₹200 | ₹240 | 5 |

Customers: **Gupta ji** (owes ₹240 for 1 Atta, from yesterday) and **Sunita didi** (owes ₹180 for 6 Doodh). Suppliers: **Amul Dairy** and **Parle**.

## What to try, ledger by ledger

These are the exact sentences tested on a fresh copy, tab by tab, in this order, starting from the sample data. Later rows build on earlier ones. For example, the first Stock row sets Atta's selling price to ₹400, which the Bikri rows then use. Say them on the tab named in the heading.

### Stock

| Use case | Say | What the app does / asks |
|---|---|---|
| Set stock, cost, selling price and alert in one sentence | Aata 12 se 30 kar de, khareed daam 300, bechne ka daam 400 aur stock alert 10 kar de | "Atta 5kg stock 12 se 30 hua. Kharid daam 200 se 300 rupaye. Bechne ka daam 240 se 400 rupaye. Stock alert 5 se 10." |
| Only prices and alert said: the stock is not touched | Chini 200, kharid daam 40, bechne ka daam 50 aur alert paanch kar de | "Chini 1kg ka kharid daam 42 se 40 rupaye. Bechne ka daam 48 se 50 rupaye. Stock alert 20 se 5." |
| A selling price below the cost is caught | Chini 260 se 300, kharid daam 50, bechne ka daam 7 aur stock alert 10 kar de | "Chini 1kg ka kharid daam ₹40 se ₹50 ho jayega, aur bechne ka daam ₹7 hai. Sahi hai?" → nahi → "Theek hai, kuch nahi likha." |
| Set stock and all three settings, bigger numbers | Chini ka stock 300 se 500 kar de, khareed daam 50, bechne ka daam 70 aur stock alert 50 kar de | "Chini 1kg stock 260 se 500 hua. Kharid daam 40 se 50 rupaye. Bechne ka daam 50 se 70 rupaye. Stock alert 5 se 50." |
| Selling price below cost, price only | Dudh ka selling price 10 kar de | "Doodh ka bechne ka daam ₹30 se ₹10 ho jayega, aur kharid daam ₹25 hai. Sahi hai?" → nahi → stays ₹30 |
| Cost above the selling price | Biscuit ka kharid daam 20 kar de | "Biscuit ka kharid daam ₹10 se ₹20 ho jayega, aur bechne ka daam ₹15 hai. Sahi hai?" → nahi → stays ₹10 |
| A new item can't go straight into stock; it comes in only through Kharid | Sabun 100 stock mein, selling price 50, cost price 40 aur stock alert das kar de | "Sabun stock mein nahi hai. Naya saaman Kharid mein supplier ke saath jodiye." Nothing is saved. The + button on the Stock tab says the same |

### Kharid: buying

| Use case | Say | What the app does / asks |
|---|---|---|
| New supplier, paid | Food Corporation se sau chini kharide, khareed ka daam 50 → paise de diye → haan | "Paise de diye ya baaki?" → confirms the new supplier → "Food Corporation se 100 Chini 1kg, 5000 rupaye, paid." |
| New stock at a different cost: the cost becomes the average | Food Corporation se chini 200, khareed ka daam 40, bechne ka daam 50 kar de → baaki | "Food Corporation se 200 Chini 1kg, 8000 rupaye, baaki. Food Corporation ko kul 8000 dena hai." Cost: 600 @ ₹50 + 200 @ ₹40 → **₹47.50** |
| No price said: the current cost is used | Amul Dairy ko dudh 320 kharidna hai → baaki | "Amul Dairy se 320 Doodh, 8000 rupaye, baaki." (₹25 each) |

### Kharid: paying suppliers

With more than one unpaid purchase, the app always asks which one, with a button per purchase (item, quantity, date and time, amount still owed). Before these rows, two more purchases were added by hand with the Kharid form: 63 Chini from Food Corporation and 320 Doodh from Amul Dairy, both baaki.

| Use case | Say | What the app does / asks |
|---|---|---|
| Money only, no name: a payment, not a purchase | 5000 rupaye de diye → Food Corporation | "Kis supplier ko diye?" → "Food Corporation ko 5000 diye. Baaki 3000." |
| Full payment, two unpaid entries of the same item | Amul Dairy ke paise de diye → tap "Doodh 320 · … · ₹8000 baaki" → haan | "Amul Dairy ke 2 hisaab baaki hain. Kaunsa?" → "Amul Dairy ka Doodh wala ₹8000 baaki hai. Poora de diya?" → "Amul Dairy ko 8000 diye." |
| Full payment with the amount said | Food Corporation ko 2992.50 paise pure de diye → tap "Chini 1kg 63 · … · ₹2992.50 baaki" | Asks which one → "Food Corporation ko 2992.50 diye. Baaki 3000." |

### Bikri (sales)

| Use case | Say | What the app does / asks |
|---|---|---|
| A cost doubling said on the Bikri tab is caught | 10 packet chini, khareed daam sau, bechne ka daam 150 | "Chini 1kg ka kharid daam ₹47.5 se ₹100 ho jayega. Sahi hai?" Nothing is saved until haan |
| A price different from the list is confirmed | Aata 10, bechne ka daam 300 | "Atta 5kg ki list price ₹400 hai. Is baar ₹300 mein bechna hai?" with buttons [Haan, ₹300] [List wala ₹400] |
| Sale at the list price, cash (no question) | Aata 10, bechne ka daam 400, cash mein | "10 Atta 5kg becha, 4000 rupaye, cash. Stock mein 20 bache." |
| Two items, by UPI | Do aata char chini UPI mein | "2 Atta 5kg becha, 800 rupaye, upi… 4 Chini 1kg becha, 200 rupaye, upi…" |
| Two items in one sentence | Do aata, char chini | "2 Atta 5kg becha, 800 rupaye, cash… 4 Chini 1kg becha, 200 rupaye, cash…" |
| Price per item below the list | Teen biscuit 8 rupaye mein beche ek | "Biscuit ki list price ₹15 hai. Is baar ₹8 mein bechna hai?" with buttons [Haan, ₹8] [List wala ₹15] |
| Same, said another way | Teen biscuit, ek biscuit ko becha ₹8 mein | Same question and buttons |
| Same, accepted; the list price does not change | Teen biscuit becha, ek biscuit ₹8 mein becha → Haan, ₹8 | "3 Biscuit becha, 24 rupaye, cash." List stays ₹15 |
| Price per item above the list, accepted | Teen biscuit beche, ek biscuit ka daam ₹20 → Haan, ₹20 | "3 Biscuit becha, 60 rupaye, cash." |
| Two items, each at its own price: one accepted, one at the list | Ek dudh 40 mein beche aur do biscuit, ek biscuit ka daam ₹30 → Haan, ₹40 → List wala ₹15 | Asks about Doodh ₹40, then Biscuit ₹30 → "1 Doodh becha, 40 rupaye… 2 Biscuit becha, 30 rupaye…" |
| Item not in stock | Ek packet kaju ka ₹50 mein beche | "Kaju stock mein nahi hai. Kaunsa saaman? (Naya saaman pehle Kharid mein jodiye.)" |

### Udhaar (credit): giving

| Use case | Say | What the app does / asks |
|---|---|---|
| New customer, at the list price | Ramesh ko ek aata udhaar diya 400 mein → han | "Ramesh ko 1 Atta 5kg udhaar. Sahi hai?" → "Ramesh ko 1 Atta 5kg udhaar, 400 rupaye. Kul baaki 400." |
| Two items: only the one off the list price is asked | Ramesh ko ek dudh 40 mein aur ek chini 50 mein udhaar diye → Haan, ₹40 | "Doodh ki list price ₹30 hai. Is baar ₹40 mein dena hai?" (Chini at ₹50 is the list price, no question) → "…Kul baaki 490." |

### Udhaar: money received (thoda / pura)

When a customer owes for more than one entry, the app asks which one the money is for, with a button per entry. Payments are never split or guessed silently.

| Use case | Say | What the app does / asks |
|---|---|---|
| Part payment, three entries | Ramesh se ₹30 mil gaye → tap "Doodh 1 · … · ₹40 baaki" | "Ramesh ke 3 hisaab baaki hain. Kaunsa?" → "Ramesh se 30 mile. Baaki 460." |
| Full payment, no name said | Pure paise mil gaye → Ramesh → tap "Atta 5kg 1 · … · ₹400 baaki" → han han | "Kiska naam?" → "Kaunsa?" → "Ramesh ka Atta 5kg wala ₹400 baaki hai. Poora mil gaya?" → "Ramesh se 400 mile. Atta 5kg pura mila." ("han han" counts as one haan) |
| Part payment that clears an entry | Ramesh se 10 mil gaye → tap "Doodh 1 · … · ₹10 baaki" | "Ramesh se 10 mile. Doodh pura mila. Baaki 50." |

### Wapas (returns)

| Use case | Say | What the app does / asks |
|---|---|---|
| A refund far from the usual price is confirmed | Do aata wapas aaya, pure ka 5000 → Haan, ₹5000 | "Atta 5kg pichhli baar ₹400 ek ka tha (2 ka ₹800). Is baar ₹5000 wapas dena hai?" with buttons → "2 Atta 5kg wapas aaya, ₹5000 wapas diye." |
| Item not in stock | Ek kaju wapas aaya | "Kaju stock mein nahi hai. Kaunsa saaman?…" |
| Two returns in one sentence, at the last sale prices | Ek biscuit wapas aaya 15, ek dudh wapas aaya 40 | Both saved: ₹15 and ₹40 wapas diye |
| Refund at the last sale price, not the list price | Ek aata wapas aaya | "1 Atta 5kg wapas aaya, ₹400 wapas diye." |
| Returning more than was sold | 50 biscuit wapas mile → nahi | "Sirf N Biscuit wapas ho sakte hain (N beche gaye the). N wapas lene hain?" → nahi → nothing saved |
| An udhaar customer returns an unpaid item: udhaar goes down, no cash | (Udhaar tab) Ramesh ko do chini udhaar diye, ek chini ka 50 → (Wapas tab) Ramesh ne do chini wapas kiye | "2 Chini 1kg wapas aaya. Ramesh ke udhaar se 100 rupaye kam…" If part of it was already paid, the paid part comes back as cash |

### Kharcha (expenses)

| Use case | Say | What the app does / asks |
|---|---|---|
| Expense, amount not caught the first time | Electricity ka kharcha ₹500 → 500 | "Kitne rupaye?" → "Electricity ka 500 rupaye kharcha likh liya." |
| Expense with amount | Transport ka kharcha ₹1000 | "Transport ka 1000 rupaye kharcha likh liya." |

## Rules and checks

Every rule works for any item, customer or supplier; nothing is hard-coded per item or phrase.

**Stock**
- A new item comes in only through Kharid, with a supplier. Stock voice and the + button on the Stock tab refuse it.
- "A se B kar do" sets the stock to B; it does not add.
- Stock, cost, selling price and alert can all change in one sentence. Saying only prices leaves the stock alone.
- Stock going down is confirmed first ("260 se 250 karna hai?").
- "10 aur aaye" adds to stock. If a new cost is said, the cost becomes the average of old and new stock.

**Price checks** (asks "Sahi hai?" with Haan / Nahi / Daam badlo)
- Cost higher than the selling price, or a selling price lower than the cost.
- A new price more than double, or less than half, of the old one.
- New stock bought for more than its selling price: "naya maal ₹X ek ka aaya hai…".

**Bikri and Udhaar**
- A price said while selling or giving udhaar is for that entry only. The list price never changes.
- A spoken price different from the list is confirmed with buttons [Haan, ₹X] [List wala ₹Y]. With two items, only the one off the list is asked.
- Selling or giving more than the stock: "Stock mein sirf N hai…".
- An item not in stock is refused. A new customer is confirmed first.

**Money received or paid**
- With more than one open entry the app always asks which one, with a button per entry. Answer by tapping, or by saying the item, date, amount still owed or quantity.
- No amount said: "₹X baaki hai. Poora mil gaya / de diya?" → nahi → "Kitne rupaye?".
- No name said: "Kiska naam?" / "Kis supplier ko diye?". Money with no item is a payment, not a purchase.
- More than is owed is refused. Paying more than the bill at purchase time: "Bill sirf ₹X hai". Someone who owes nothing: "koi baaki nahi hai".

**Wapas**
- The refund is at the last sale price, not the list price. A different refund is confirmed with buttons.
- Returning more than was sold is blocked.
- An udhaar customer's unpaid item is cut from their udhaar, with no cash. If part was already paid, that part comes back as cash.

**Delete and totals**
- A paid udhaar or purchase can't be deleted until its payment entry is deleted. An udhaar with a return can't be deleted until the return is deleted.
- Deleting a purchase puts the cost price back (undoes the average).
- "Lena hai" and "Dena hai" add up only the people who actually owe.

**Voice**
- The mic listens until about 3 seconds of silence, stops after 8 seconds with no speech, and after 20 seconds at most. If Chrome cuts the sentence in between, the pieces are joined.
- Answers to the app's own questions (numbers, haan / nahi, names, buttons) are understood without the AI.
- When the AI is unsure (below 70%), the app confirms before saving.

## Known limits

- Returning more of an item than the customer took on udhaar gives cash back instead of cutting the udhaar.
- Chrome sometimes mishears or joins Hindi number words (for example "char chini" heard as "charchhini", or 260 as 207).
- Two different actions in one sentence ("udhaar diye, 50 mile") save only one of them.
- "Sab paise mil gaye" with several open entries asks which one; it does not clear all of them at once.
- Stock items can't be deleted, and there is no voice delete yet.

## How it understands speech

1. **Chrome's speech recognition** turns speech into text (Hinglish uses en-IN, Hindi uses hi-IN). It keeps listening until about 3 seconds of silence, so one sentence stays one entry.
2. A **free AI model** reads the sentence and fills in a form: what happened (sale, udhaar, purchase…), item, quantity, prices, customer or supplier.
3. The **app's own rules** check that form before anything is saved. Short answers to its questions (numbers, haan / nahi, names, button taps) are handled by the app itself, without the AI.


## How the numbers are worked out

- **Profit (munafa)** = for every item sold: selling price − cost price, plus profit on udhaar once the money comes in, minus expenses, minus the profit lost on returns.
- Buying stock and paying a supplier do not change profit. The cost is counted when the item is sold.
- **Cost price** is the average of the old and new stock whenever new stock comes in with a cost (for example 10 @ ₹25 + 20 @ ₹28 → ₹27). Each sale keeps the cost price it was made at.
- A price said during a sale, udhaar or return is used for that entry only. The list price changes only in Stock or through a purchase.
- The total udhaar owed never shows below ₹0.

## AI services, limits, and what happens if they stop

Voice understanding uses free cloud AI that needs no key or account: **Pollinations** and **OVHcloud AI Endpoints**. These free services allow only a few replies per minute per internet connection, so the app sometimes shows a short countdown and then tries again by itself.

If the free AI is slow or stops working, the rest of the app keeps working: short spoken answers (numbers, haan / nahi, names) are still understood, and the typing box and all the forms work as normal.

Chrome sometimes hears Hindi number words as English words (for example "das" as "does", "sau" as "so"). Saying digits clearly, or using the हिं mode, helps.

## Optional settings

Copy `.env.example` to `.env` only if you want to change something. Everything works with it empty.

| Setting | What it does |
|---|---|
| `POLLINATIONS_API_KEY` | A free Pollinations key (no payment) raises the free AI limit |
| `FREE_AI_URL`, `FREE_AI_MODEL`, `OVH_AI_URL` | Point the app at a different compatible AI endpoint |

## Data

All data is kept in `data/khata.db` (SQLite) on your computer. To start again with fresh sample data, stop the app, delete the `data` folder, and run `docker compose up --build` again.

## Project layout

```
app/
  main.py         API endpoints
  understand.py   voice: AI prompt, answers to questions, checks before saving
  ledger.py       saving, changing and deleting entries, with stock and price rules
  calc.py         balances, profit, lists, search and dates
  db.py           database setup and sample data
  schema.sql      tables
  static/         the web app (HTML, CSS, JavaScript)
docker-compose.yml
Dockerfile
```

## Troubleshooting

- **Mic does nothing:** use Chrome, open the page as `http://localhost:3000`, and allow the microphone (lock icon in the address bar).
- **"AI se jud nahi paya" or a countdown:** the free AI limit was reached. Wait for the countdown, or type the sentence; numbers and haan / nahi answers still work.
- **Old screen after an update:** press Ctrl + Shift + R.
- **"port is already allocated" when starting:** something else is using port 3000. Stop it, or stop the other copy with `docker compose down`, then start again.
- **"Cannot connect to the Docker daemon":** Docker Desktop is not running. Open it and wait for Engine running.
