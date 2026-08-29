The user must be notified.
Telegram API is the best option as trade off simplicity and efforts.

Message structure:
- Category: string
- Price: number
- link: url_string

Example of clickable update:
```
import requests

BOT_TOKEN = "YOUR_TELEGRAM_BOT_TOKEN"
CHAT_ID = "YOUR_CHAT_ID"

def send_item_with_button(category: str, price: float, link: str):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    
    message_text = (
        f"📦 <b>New Listing Detected</b>\n\n"
        f"🏷️ <b>Category:</b> {category}\n"
        f"💰 <b>Price:</b> ${price:,.2f}"
    )
    
    payload = {
        "chat_id": CHAT_ID,
        "text": message_text,
        "parse_mode": "HTML",
        "reply_markup": {
            "inline_keyboard": [
                [
                    {"text": "🔗 Open Product Link", "url": link}
                ]
            ]
        }
    }
    
    response = requests.post(url, json=payload)
    return response.json()

# Example Usage
send_item_with_button(
    category="Laptops",
    price=1199.50,
    link="https://example.com/laptop/456"
)
```