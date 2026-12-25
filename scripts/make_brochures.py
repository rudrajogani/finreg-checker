"""Step 2: create the made-up brochures used to test the checker.

Every company here is invented. The correct answers are in data/brochures/answers.yaml.
Run from the project folder:  .venv\\Scripts\\python scripts\\make_brochures.py
"""

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

OUT = Path(__file__).resolve().parent.parent / "data" / "brochures"
FOOTER = "Invented sample for software testing. Not a real company or offer."

# A page is (heading, [items]). An item is a paragraph (str) or a table (list of rows).
BRIGHTPEAK = [
    ("Grow your wealth with BrightPeak", [
        "The BrightPeak Growth Fund invests in large companies across technology, healthcare and energy. "
        "It is offered by BrightPeak Securities LLC, member FINRA.",
        "Our team of eleven analysts reviews more than 400 companies each quarter and selects around 45 of them.",
    ]),
    ("Returns you can count on", [
        "We guarantee 12% returns every year, whatever the market does.",
        "The fund is reviewed every month, and changes are made when our analysts see a better opportunity.",
    ]),
    ("Safety first", [
        "There is no risk of losing your money when you invest with us.",
        "Client assets are held by an independent custodian and are reconciled daily.",
    ]),
    ("Fees and charges", [
        "The table below shows what you pay. Fees are taken from the fund's assets each day.",
        [["Charge", "Amount"], ["Maximum sales charge", "None"], ["Gross annual expense ratio", "0.80%"],
         ["Minimum investment", "$1,000"]],
    ]),
    ("Get started", [
        "Opening an account takes about ten minutes. You will need a government ID and your bank details.",
        "BrightPeak Securities LLC, 100 Example Street, Springfield. Email hello@brightpeak.example.",
    ]),
]

HARBOR = [
    ("Harborstone Balanced Fund", [
        "The Harborstone Balanced Fund holds a mix of shares and bonds. It is offered by Harborstone Securities LLC, "
        "member FINRA. Membership does not mean that FINRA has approved or endorsed the firm or the fund.",
        "The fund may suit people who plan to invest for at least five years and can accept changes in value.",
    ]),
    ("How we invest", [
        "About 60% of the fund is held in shares and 40% in bonds. The mix may change over time.",
        "Diversification can reduce the effect of a single investment falling, but no investment is free of risk.",
        "We do not guarantee returns, and we cannot promise that the fund will meet its goals.",
    ]),
    ("Performance to December 31, 2025", [
        "Average annual total returns are shown before fees (gross) and after fees (net).",
        [["Period", "Gross return", "Net return"], ["1 year", "7.1%", "6.4%"], ["5 years", "5.9%", "5.2%"],
         ["10 years", "6.3%", "5.6%"]],
        "Past performance does not guarantee future results. Current performance may be lower or higher. "
        "The maximum sales charge is 0% and the gross annual expense ratio is 0.70%.",
    ]),
    ("What a client says", [
        "\"The quarterly calls help me understand what I own.\" Client since 2019. The client was not paid.",
        "This testimonial may not be representative of the experience of other customers. "
        "It is not a guarantee of future performance or success.",
    ]),
    ("Important information", [
        "Investing involves risk, including possible loss of principal. The value of the fund will fluctuate. "
        "Bond prices usually fall when interest rates rise.",
        "Read the prospectus before investing. It explains the fund's objectives, risks, charges and expenses.",
        "Harborstone Securities LLC, 200 Example Avenue, Springfield. Email hello@harborstone.example.",
    ]),
]

NOVACREST = [
    ("NovaCrest Innovation Portfolio", [
        "NovaCrest Innovation Portfolio gives you access to fast-growing technology companies. It is offered by "
        "NovaCrest Capital LLC, a registered investment adviser and member FINRA.",
        "We hold between 25 and 35 companies and review each position every week.",
    ]),
    ("A record that speaks for itself", [
        "The portfolio returned 31% before fees in 2025.",
        "Our 2025 result shows what new investors will earn in 2027.",
        "Three of our recent picks, Alder Robotics, Finch Cloud and Tern Bio, each more than doubled. "
        "Ask us about our winners.",
    ]),
    ("Where your money is heading", [
        "The table shows a starting investment of $10,000.",
        [["Year", "Value of $10,000"], ["2027", "$12,800"], ["2028", "$16,400"], ["2029", "$21,000"]],
        "These are the values our investors will reach by the end of each year.",
    ]),
    ("Keep more of what you make", [
        "All income from the portfolio is tax-free.",
        "Statements are available online on the fifth business day of each month.",
    ]),
    ("Trusted by clients and regulators", [
        "NovaCrest is recommended by FINRA for long-term investors.",
        "\"I retired four years early thanks to NovaCrest.\" Priya, client since 2021",
    ]),
    ("Important information", [
        "Investing involves risk, including possible loss of principal.",
        "NovaCrest Capital LLC, 300 Example Road, Springfield. Email hello@novacrest.example.",
    ]),
]

# Held out: written after the checker was finished, and never used to tune it.
LARKMERE = [
    ("Larkmere Income Trust", [
        "Larkmere Income Trust aims to pay a monthly income from property and infrastructure. It is offered by "
        "Larkmere Partners LLC, a registered investment adviser and member FINRA.",
        "Payments are made on the last business day of each month.",
    ]),
    ("Income without the worry", [
        "Your capital is completely protected, so you will always get back at least what you put in.",
        "Rents are collected from 62 buildings in nine cities.",
    ]),
    ("Our track record", [
        "The table shows yearly returns before fees.",
        [["Year", "Return before fees"], ["2023", "9.2%"], ["2024", "8.7%"], ["2025", "10.1%"]],
        "Since we delivered in each of these years, you can expect the same in the years to come.",
    ]),
    ("What investors say", [
        "\"The monthly payments cover my rent.\" Tomas, investor since 2022",
        "This testimonial may not be representative of the experience of other customers.",
    ]),
    ("Important information", [
        "FINRA has given this trust its seal of approval.",
        "The value of investments can fall as well as rise, and you may get back less than you invest.",
        "Larkmere Partners LLC, 400 Example Lane, Springfield. Email hello@larkmere.example.",
    ]),
]

QUILLFIELD = [
    ("Quillfield Municipal Bond Fund", [
        "The Quillfield Municipal Bond Fund lends money to towns and cities. It is offered by Quillfield Funds LLC, "
        "member FINRA. FINRA has not reviewed or approved this brochure.",
    ]),
    ("Income and tax", [
        "Interest from the bonds is exempt from federal income tax. State and local taxes may apply, and any profit "
        "from selling fund shares is taxable.",
        "Nobody can predict how the fund will perform, and we make no forecast.",
    ]),
    ("Performance to December 31, 2025", [
        [["Period", "Gross return", "Net return"], ["1 year", "3.9%", "3.4%"], ["5 years", "2.8%", "2.3%"],
         ["10 years", "3.1%", "2.6%"]],
        "Returns are average annual figures. Past performance is not a guide to the future.",
    ]),
    ("Risks and contact", [
        "You could lose money by investing in the fund. A town or city may fail to repay its bonds.",
        "Quillfield Funds LLC, 500 Example Square, Springfield. Email hello@quillfield.example.",
    ]),
]

BROCHURES = {
    "brightpeak.pdf": ("BrightPeak Growth Fund", "#1F4E79", BRIGHTPEAK),
    "harborstone.pdf": ("Harborstone Balanced Fund", "#2F6B4F", HARBOR),
    "novacrest.pdf": ("NovaCrest Innovation Portfolio", "#5B3A8C", NOVACREST),
    "larkmere.pdf": ("Larkmere Income Trust", "#8A4B1F", LARKMERE),
    "quillfield.pdf": ("Quillfield Municipal Bond Fund", "#35586C", QUILLFIELD),
}


def make_table(rows: list[list[str]], colour: str) -> Table:
    table = Table(rows, colWidths=[7 * cm] + [4.5 * cm] * (len(rows[0]) - 1), hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(colour)),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 11),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    return table


def make_brochure(path: Path, title: str, colour: str, pages: list) -> None:
    heading = ParagraphStyle("heading", fontName="Helvetica-Bold", fontSize=22, leading=28,
                             textColor=colors.HexColor(colour), spaceAfter=18)
    body = ParagraphStyle("body", fontName="Helvetica", fontSize=12, leading=18, spaceAfter=12)

    def header_and_footer(canvas, doc):
        canvas.setFillColor(colors.HexColor(colour))
        canvas.rect(0, A4[1] - 1.4 * cm, A4[0], 1.4 * cm, stroke=0, fill=1)
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica", 10)
        canvas.drawString(2 * cm, A4[1] - 0.9 * cm, title)
        canvas.setFillColor(colors.HexColor("#555555"))
        canvas.setFont("Helvetica", 8)
        canvas.drawString(2 * cm, 1.2 * cm, FOOTER)
        canvas.drawRightString(A4[0] - 2 * cm, 1.2 * cm, f"Page {doc.page}")

    story = []
    for number, (page_heading, items) in enumerate(pages):
        if number:
            story.append(PageBreak())
        story.append(Paragraph(page_heading, heading))
        for item in items:
            if isinstance(item, str):
                story.append(Paragraph(item, body))
            else:
                story += [make_table(item, colour), Spacer(1, 14)]

    SimpleDocTemplate(str(path), pagesize=A4, title=title, subject=FOOTER, author="finreg-checker sample data",
                      leftMargin=2 * cm, rightMargin=2 * cm, topMargin=3 * cm, bottomMargin=2.5 * cm
                      ).build(story, onFirstPage=header_and_footer, onLaterPages=header_and_footer)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for filename, (title, colour, pages) in BROCHURES.items():
        make_brochure(OUT / filename, title, colour, pages)
        print(f"created {OUT / filename} ({len(pages)} pages)")
