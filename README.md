# Bolkar Khata

A voice-first bookkeeping app for kirana shopkeepers. The shopkeeper speaks one sentence in Hinglish or Hindi, and the app records it in the right ledger: sales, udhaar (credit), purchases from suppliers, expenses, returns and stock. Every entry can also be added, changed or deleted by hand, and a wrong entry can be undone.

## Run it (one command, no keys)

You need Docker Desktop, Google Chrome and an internet connection.

```
docker compose up --build
```

Open http://localhost:3000 in **Chrome** and allow the microphone when asked.

No API key, account or `.env` file is needed. The **हिं** button at the top switches the app (and the speech language) between Hinglish and Hindi.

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

Every row below was checked on a fresh copy with this sample data. Each row starts from the sample data, not from the row above it. The replies are what the app says.

### Stock

| Use case | Say | What the app does / asks |
|---|---|---|
| A new item can't be added straight to stock: it comes in only through Kharid, with a supplier | Sabun 10, khareed daam 25, bechne ka daam 30 | "Sabun stock mein nahi hai. Naya saaman Kharid mein supplier ke saath jodiye." Nothing is saved. (The + button on the Stock tab says the same.) |
| Set stock to an exact number (a correction, not an addition) | Atta 12 se 20 kar do | "Atta 5kg stock 12 se 20 hua." |
| Set stock and change both prices, with CP / SP said as letters | Atta 12 se 20 kar do, CP 210 rakho, SP 250 kar do | "Stock 12 se 20 hua. Kharid daam 200 se 210. Bechne ka daam 240 se 250." |
| Set stock and stock alert in one sentence | Doodh 24 se 30 kar do aur stock alert 15 kar do | "Doodh stock 24 se 30 hua. Stock alert 10 se 15." |
| A big price jump is confirmed first | Doodh 24 se 30 kar do aur bechne ka daam 70 kar do | "Bechne ka daam ₹30 se ₹70 ho jayega. Sahi hai?" → haan → both saved |
| Stock going down is confirmed first | Chini ka stock 260 se 250 kar do | "Chini 1kg ka stock 260 se 250 karna hai?" → haan → saved |
| Four changes in one sentence | Chini 260 se 300, kharidne ka daam 44, bechne ka daam 50, stock alert 25 | "Stock 260 se 300 hua. Kharid daam 42 se 44. Bechne ka daam 48 se 50. Stock alert 20 se 25." |
| Cost above the selling price is caught | Chini ka kharidne ka daam 60 kar do | "Kharid daam ₹42 se ₹60 ho jayega, aur bechne ka daam ₹48 hai. Sahi hai?" → nahi → nothing changes |
| Change only the cost ("kharidne ka daam" is the cost, not a purchase) | Biscuit Parle G kharidne ka daam 9 rupaye | "Biscuit ka naya kharid daam 9 rupaye." |
| Change only the stock alert | Biscuit ka stock alert 20 | "Biscuit ka stock alert 30 se 20." |
| Change only the selling price | Doodh ka selling price 32 | "Doodh ka naya daam 32 rupaye." |
| More stock arrives without a supplier (not a purchase) | Doodh 10 aur aaye | "Doodh stock 24 se 34 hua." |
| More stock arrives at a new cost: the cost becomes the average | Doodh 10 aaye, kharid 26 | "Doodh stock 24 se 34 hua. Kharid daam 25 se 25.29." |

### Bikri (sales)

| Use case | Say | What the app does / asks |
|---|---|---|
| Simple sale, cash | do doodh becha cash mein | "2 Doodh becha, 60 rupaye, cash. Stock mein 22 bache." Profit +₹10 |
| Cash or UPI not said (cash is used) | do doodh becha | "2 Doodh becha, 60 rupaye, cash." |
| Price per item said, same as the list price (no question) | char doodh bech diye 30 rupaye ek | "4 Doodh becha, 120 rupaye, cash. Stock mein 20 bache." |
| Quantity said as a word | paanch biscuit bech diye | "5 Biscuit becha, 75 rupaye, cash." |
| Quantity not said | doodh becha | "Kitne Doodh?" → 3 → "3 Doodh becha, 90 rupaye, cash." |
| Price different from the list is confirmed; the list price does not change | ek doodh 35 mein becha | "Doodh ki list price ₹30 hai. Is baar ₹35 mein bechna hai?" with buttons [Haan, ₹35] [List wala ₹30] → Haan → sold at ₹35, list stays ₹30 |
| Same, list price chosen | ek doodh 35 mein becha → List wala ₹30 | "1 Doodh becha, 30 rupaye, cash." |
| Two items in one sentence | do doodh aur ek biscuit becha | Two sales saved: "2 Doodh becha, 60 rupaye… 1 Biscuit becha, 15 rupaye…" |
| Two items, each at its own different price | ek doodh 40 mein aur do biscuit 20 mein ek | Asks about Doodh ₹40 → haan → asks about Biscuit ₹20 → haan → both saved |
| Selling more than is in stock | 500 doodh becha | "Stock mein sirf 24 Doodh hai, 500 nahi. 24 bechna hai?" |
| Item not in stock | do kaju becha | "Kaju stock mein nahi hai. Kaunsa saaman? (Naya saaman pehle Kharid mein jodiye.)" |
| Sale by UPI | teen biscuit UPI se becha | "3 Biscuit becha, 45 rupaye, upi." |

### Udhaar (credit): giving

| Use case | Say | What the app does / asks |
|---|---|---|
| Give on udhaar (no profit until paid) | Gupta ji ko teen doodh udhaar diye | "Gupta ji ko 3 Doodh udhaar, 90 rupaye. Kul baaki 330." Profit unchanged |
| Price different from the list is confirmed | Gupta ji ko ek doodh 35 mein udhaar | "Doodh ki list price ₹30 hai. Is baar ₹35 mein dena hai?" → haan → ₹35 |
| Two items in one sentence | Gupta ji ko char doodh aur teen biscuit do | "4 Doodh udhaar, 120 rupaye… 3 Biscuit udhaar, 45 rupaye. Kul baaki 405." |
| Two items, each at its own different price | Gupta ji ko do doodh 35 mein aur do biscuit 20 mein udhaar diya | Asks about each price in turn, then saves both |
| New customer is confirmed first | Mohan ko ek doodh udhaar | "Mohan ko 1 Doodh udhaar. Sahi hai?" → haan → Mohan is created |
| New customer and two items in one sentence | Mohan ko char doodh aur teen biscuit do | "Mohan ko 4 Doodh udhaar aur Mohan ko 3 Biscuit udhaar. Sahi hai?" → haan → both saved, Mohan created |
| More than is in stock | Gupta ji ko 40 atta diye | "Stock mein sirf 12 Atta hai, 40 nahi. 12 dena hai?" |
| Item not in stock | Gupta ji ko do kaju udhaar | "Kaju stock mein nahi hai. Kaunsa saaman?…" |

### Udhaar: money received (thoda / pura)

When a customer owes for more than one entry, the app asks which one the money is for, with a button per entry (item, quantity, date and time, amount still owed). Answer by tapping, or by saying the item, the date, the amount still owed or the quantity. Payments are never split or guessed silently.

| Use case | Gupta ji owes | Say | What the app does / asks |
|---|---|---|---|
| Part payment, several entries | Atta (₹240) and Doodh 3 (₹90) | Gupta ji se 60 mile | "Gupta ji ke 2 hisaab baaki hain. Kaunsa?" → "doodh wala" → ₹60 to Doodh. Profit +₹10 |
| Part payment, same item twice, same price | Doodh 2 (28 Nov, ₹60) and Doodh 2 (29 Nov, ₹60) | Gupta ji se 20 mile | Asks which → "29" → ₹20 to the 29 Nov entry |
| Full payment, same item twice, different price | Doodh 2 (₹60) and Doodh 2 at ₹35 (₹70) | Gupta ji ke doodh ke paise mil gaye | Asks which → "28" → "Doodh wala ₹60 baaki hai. Poora mil gaya?" → haan → "Doodh pura mila." |
| Part payment picked by the amount still owed | same | Gupta ji ne doodh wale ke 30 diye → "70 wala" | ₹30 to the entry with ₹70 owed |
| Quantity in the sentence picks the entry (no question) | Doodh 2 and Doodh 4 | Gupta ji ne 4 doodh wale ke 50 diye | ₹50 to the Doodh-4 entry |
| Full payment for one item, different items owed (no question) | Doodh 2 (₹60) and Biscuit 3 (₹45) | Gupta ji ke doodh ke paise mil gaye | "Doodh wala ₹60 baaki hai. Poora mil gaya?" → haan |
| "Poora?" → nahi → part amount | same | Gupta ji ke doodh ke paise mil gaye → nahi → 40 | "Kitne rupaye?" → ₹40 to Doodh |
| Full payment, only one entry owed | Sunita didi: Doodh 6 (₹180) | Sunita didi ne pure paise de diye | "Sunita didi ka Doodh wala ₹180 baaki hai. Poora mil gaya?" → haan → nothing owed |
| On the customer's own page, no name said | Doodh and Biscuit | 20 mile | Asks which → "biscuit wala" → saved for Gupta ji |
| Name not said | — | ₹40 udhaar mil gaya | "Kiska naam?" → Gupta ji → saved |
| Only the item said, no name | — | Atta ke 240 mil gaye | "Kiska naam?" → Gupta ji → "Gupta ji se 240 mile. Atta pura mila." |
| More money than owed is refused | — | Gupta ji se 5000 mile | "…sirf ₹X baaki hai." |
| Customer who owes nothing | — | Sunita didi se 100 mile (after she has paid) | "Sunita didi ka koi baaki nahi hai." |

### Kharid (purchases from suppliers)

| Use case | Say | What the app does / asks |
|---|---|---|
| Purchase, price per item, paid | Amul Dairy se 20 doodh liye, 25 rupaye ek ka, paise de diye | "Amul Dairy se 20 Doodh, 500 rupaye, paid." Stock +20 |
| Purchase, total price, not paid yet | Amul Dairy se 20 doodh liye, 500 mein, baaki | "…500 rupaye, baaki. Amul Dairy ko kul 500 dena hai." (₹25 each worked out) |
| Paid or not, not said | Amul Dairy se 20 doodh liye 26 ek ka | "Paise de diye ya baaki?" |
| CP and SP said as letters | Amul Dairy se 10 biscuit kharide CP 10 SP 15, baaki | "Amul Dairy se 10 Biscuit, 100 rupaye, baaki. Amul Dairy ko kul 100 dena hai." |
| Part paid at the time of buying | Amul Dairy se 10 doodh liye 26 ek ka, 100 diye | "…260 rupaye. 100 diye, 160 baaki." |
| Paying more than the bill is caught | Amul Dairy se 2 doodh liye 26 ek ka, 100 diye | "Bill sirf ₹52 hai. ₹52 diye?" |
| New stock costing more than its selling price | Amul Dairy se 20 doodh liye, sau rupaye ek ka | "Doodh ka naya maal ₹100 ek ka aaya hai, jo bechne ke daam ₹30 se zyada hai. Sahi hai?" |
| "Sau rupaye mein" is the total for all (₹5 each), a big drop, so it asks | Amul Dairy se 20 doodh liye, sau rupaye mein | "Doodh ka naya maal ₹5 ek ka aaya hai (abhi kharid daam ₹25 hai). Sahi hai?" |
| New item bought from a supplier, with a selling price | Parle se 10 shampoo liye, 100 ek ka, bechenge 150, paise de diye | Confirms the new item, then saves it with cost ₹100 and selling price ₹150 |
| New supplier is confirmed first | Naya Wholesale se 5 chini liye 42 ek ka, baaki | "Naya Wholesale se 5 Chini kharid, baaki. Sahi hai?" → haan |
| On the Kharid tab without a supplier: "nahi" makes it plain stock | 10 doodh liye 26 ek ka → nahi | "Kis supplier se?" → nahi → "Doodh stock 24 se 34 hua." |
| A new item on the Kharid tab without a supplier is refused | 10 sabun liye 25 ek ka → nahi | "Kis supplier se?" → nahi → "Sabun stock mein nahi hai. Naya saaman Kharid mein supplier ke saath jodiye." |

### Kharid: paying suppliers (thoda / pura)

Works exactly like udhaar money received: with more than one unpaid purchase, the app asks which one.

| Use case | Amul Dairy is owed | Say | What the app does / asks |
|---|---|---|---|
| Part payment, several purchases | Doodh 10 (₹250), Doodh 4 (₹100), Biscuit 20 (₹200) | Amul Dairy ko 100 diye | "Amul Dairy ke 3 hisaab baaki hain. Kaunsa?" → "biscuit wala" → ₹100 to Biscuit |
| Part payment for an item bought twice | Doodh 10 and Doodh 4 | Amul Dairy ko doodh ke 50 diye | Asks which of the two Doodh purchases → "29" → saved |
| Full payment picked by quantity (no question) | Doodh 10 and Doodh 4 | Amul Dairy ko 10 doodh wale ke pure paise de diye | "Amul Dairy ka Doodh wala ₹250 baaki hai. Poora de diya?" → haan |
| Supplier name not heard: it is a payment, not a purchase | — | 200 rupaye diye | "Kis supplier ko diye?" → Amul Dairy → asks which purchase |
| Supplier name corrected mid-sentence | Doodh 10 (₹250) | Parle sorry Amul Dairy ko 100 chukaya | "Amul Dairy ko 100 diye. Baaki 150." |
| Supplier who is owed nothing | — | Parle ko 100 diye | "Parle ka koi baaki nahi hai." |

### Wapas (returns)

| Use case | Say | What the app does / asks |
|---|---|---|
| Return at the last sale price | 1 doodh wapas aaya | "1 Doodh wapas aaya, ₹30 wapas diye. Stock 25 hua." |
| Refund different from the usual price is confirmed | 2 doodh wapas aaye, 70 rupaye diye | "Doodh pichhli baar ₹30 ek ka tha (2 ka ₹60). Is baar ₹70 wapas dena hai?" with buttons [Haan, ₹70] [₹60 wapas] |
| The usual price chosen instead | 2 doodh wapas, 56 rupaye diye → ₹60 wapas | "2 Doodh wapas aaya, ₹60 wapas diye." |
| Refund said as "mile" | 1 doodh wapas aaya, 25 mile | "Doodh pichhli baar ₹30 ek ka tha. Is baar ₹25 wapas dena hai?" → haan → "₹25 wapas diye." |
| Two returns in one sentence, one with its own price | 1 doodh 35 mein wapas aaya aur 1 atta wapas aaya | Asks about the Doodh ₹35 → haan → "1 Doodh wapas aaya, ₹35 wapas diye… 1 Atta wapas aaya, ₹240 wapas diye." |
| A customer who has not paid returns an item: their udhaar goes down, no cash | Sunita didi ne 2 doodh wapas kiye | "…Sunita didi ke udhaar se 60 rupaye kam. Ab Sunita didi pe 120 rupaye baaki." |
| Returning more than was sold | 50 doodh wapas aaye | "Sirf N Doodh wapas ho sakte hain (N beche gaye the)." |
| Item not in stock | 2 kaju wapas aaye | "Kaju stock mein nahi hai. Kaunsa saaman?…" |

### Kharcha (expenses)

| Use case | Say | What the app does / asks |
|---|---|---|
| Expense with amount | bijli ka bill 500 diya | "Bijli ka 500 rupaye kharcha likh liya." Profit −₹500 |
| Small expense | chai pe 40 kharch hue | "Chai ka 40 rupaye kharcha likh liya." |
| Amount not said | kiraya diya | "Kitne rupaye?" → 5000 → saved |

## How it understands speech

1. **Chrome's speech recognition** turns speech into text (Hinglish uses en-IN, Hindi uses hi-IN). It keeps listening until about 3 seconds of silence, so one sentence stays one entry.
2. A **free AI model** reads the sentence and fills in a form: what happened (sale, udhaar, purchase…), item, quantity, prices, customer or supplier.
3. The **app's own rules** check that form before anything is saved. Short answers to its questions (numbers, haan / nahi, names, button taps) are handled by the app itself, without the AI.

Nothing is hard-coded per item or phrase: every check works for any item, customer or supplier.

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
