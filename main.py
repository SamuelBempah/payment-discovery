"""Command-line version of TillScout (the desktop app is app.py)."""
from src.engine import find_candidates, investigate


def clean_address(text):
    text = text.strip()
    if text and not text.lower().startswith("http"):
        text = "https://" + text
    return text


def ask_for_website(company_name):
    candidates = find_candidates(company_name, limit=3)

    if not candidates:
        print("No website found automatically.")
        return clean_address(input("Type the website address: "))

    print("\nLikely websites:")
    for number, candidate in enumerate(candidates, start=1):
        print(f"  {number}. {candidate['title']}")
        print(f"     {candidate['url']}")

    answer = input("\nPress Enter for 1, type 2 or 3 to choose another, "
                   "or paste your own address: ").strip()

    if answer == "":
        return candidates[0]["url"]
    if answer.isdigit() and 1 <= int(answer) <= len(candidates):
        return candidates[int(answer) - 1]["url"]
    return clean_address(answer)


def main():
    print("=== TillScout: payment method discovery ===")
    company_name = input("Enter the company name: ").strip()
    if company_name == "":
        print("You did not enter a name.")
        return

    website = ask_for_website(company_name)
    print(f"\nWebsite chosen: {website}\n")

    result = investigate(
        company_name, website,
        progress=lambda event: print(f"  [{event['percent']:>3}%] {event['message']}"),
    )

    print(f"\nChannel: {result['channel']}")
    if result["status"] == "blocked":
        print(f"Website blocked automated access ({result['blocked_reason']}).")
        print("Status: BLOCKED - needs a manual check by an officer.")
    if not result["methods"]:
        print("No payment terms found.")
        return

    print("\n=== SUMMARY ===")
    for row in result["methods"]:
        print(f"\n{row['term']}  ({row['category']})")
        print(f"  Confidence: {row['confidence']}  (points: {row['points']})")
        for page_url, label in row["pages"].items():
            print(f"  - {label}: {page_url}")


if __name__ == "__main__":
    main()
