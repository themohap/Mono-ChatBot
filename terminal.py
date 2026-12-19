"""
Terminal simulator: you play the customer, the bot answers.

Run:
    python terminal.py                 # uses a fake customer phone number
    python terminal.py 01234567890     # pretend to be a specific phone number

Type 'quit' to exit. Owner alerts appear in a separate boxed block.
"""

import sys

from engine import Bot
from storage import make_storage


def main():
    # Make Arabic print/read correctly even when output is piped or on Windows.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdin.reconfigure(encoding="utf-8")

    phone = sys.argv[1] if len(sys.argv) > 1 else "01012345678"
    storage = make_storage()  # local files or Google Sheets, per config.json
    bot = Bot(storage)
    session = bot.new_session(phone, channel="terminal")

    print(f"=== Simulating a customer ({phone}) chatting with: {bot.s['business_name']} ===")
    print("Type your messages. 'quit' to exit.")

    while True:
        try:
            text = input("\nCustomer > ")
        except EOFError:
            break
        if text.strip().lower() in ("quit", "exit"):
            break
        if not text.strip():
            continue

        for recipient, message in bot.handle(session, text):
            if recipient == "owner":
                print("\n  +---------- ALERT TO OWNER ----------")
                for line in message.splitlines():
                    print(f"  | {line}")
                print("  +------------------------------------")
            else:
                print("\nBot >")
                for line in message.splitlines():
                    print(f"  {line}")


if __name__ == "__main__":
    main()
