import time
import tldextract
from bs4 import BeautifulSoup
from src.find_website import search_websites, rank_candidates, search_payment_snippets
from src.fetcher import get_page
from src.discover import find_links, rank_links
from src.extract import load_keywords, find_payment_terms
from src.score import summarise


def clean_address(text):
    text = text.strip()
    if text and not text.lower().startswith("http"):
        text = "https://" + text
    return text


def ask_for_website(company_name):
    candidates = rank_candidates(company_name, search_websites(company_name))[:3]

    if not candidates:
        print("No website found automatically.")
        return clean_address(input("Type the website address: "))

    print("\nLikely websites:")
    for number, candidate in enumerate(candidates, start=1):
        print(f"  {number}. {candidate['title']}")
        print(f"     {candidate['url']}")

    answer = input("\nPress Enter for 1, type 2 or 3 to choose another, or paste your own address: ").strip()

    if answer == "":
        return candidates[0]["url"]
    if answer.isdigit() and 1 <= int(answer) <= len(candidates):
        return candidates[int(answer) - 1]["url"]
    return clean_address(answer)


def collect_site_pages(website):
    page = get_page(website)
    if not page["ok"]:
        print(f"Could not download the company website: {page['error']}")
        print("Status: BLOCKED - needs a manual check by an officer.")
        return []

    soup = BeautifulSoup(page["html"], "lxml")
    title = soup.title.string.strip() if soup.title and soup.title.string else "(no title)"
    print(f"Downloaded {len(page['html'])} characters from {page['url']}")
    print(f"Page title: {title}")

    links = find_links(page["html"], page["url"])
    print(f"Found {len(links)} links on the same website.")

    best = rank_links(links)
    print("\nMost promising pages:")
    for item in best:
        print(f"  [{item['score']}] {item['text'] or '(no text)'}")
        print(f"       {item['url']}")

    pages = [{"url": page["url"], "html": page["html"], "source": "company website"}]

    for item in best:
        print(f"\nChecking {item['url']} ...")
        time.sleep(1)
        extra = get_page(item["url"])
        if extra["ok"]:
            pages.append({"url": extra["url"], "html": extra["html"], "source": "company website"})
        else:
            print(f"  Skipped: {extra['error']}")

    return pages


def main():
    print("=== Payment Method Discovery ===")
    company_name = input("Enter the company name: ").strip()

    if company_name == "":
        print("You did not enter a name.")
        return

    print(f"You entered: {company_name}")
    print("Searching for the website...")
    website = ask_for_website(company_name)
    print(f"\nWebsite chosen: {website}")
    company_domain = tldextract.extract(website).top_domain_under_public_suffix.lower()

    print("\nDownloading the home page...")
    pages_to_check = collect_site_pages(website)

    print("\nLooking for payment information in public search results...")
    pages_to_check.extend(search_payment_snippets(company_name))

    keywords = load_keywords()
    all_evidence = []
    for checked in pages_to_check:
        for found in find_payment_terms(checked["html"], checked["url"], keywords):
            found["source"] = checked["source"]
            all_evidence.append(found)

    print(f"\nPages and snippets checked: {len(pages_to_check)}")
    if not all_evidence:
        print("No payment terms found.")
        return

    print("\n=== SUMMARY ===")
    for row in summarise(all_evidence, company_domain):
        print(f"\n{row['term']}  ({row['category']})")
        print(f"  Confidence: {row['confidence']}  (points: {row['points']})")
        for page_url, label in row["pages"].items():
            print(f"  - {label}: {page_url}")

    print("\n=== EVIDENCE QUOTES ===")
    for found in all_evidence:
        print(f"\n[{found['term']}] {found['page']}")
        print(f"  ...{found['quote']}...")


if __name__ == "__main__":
    main()