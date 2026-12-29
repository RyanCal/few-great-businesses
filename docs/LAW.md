# The rules we looked at

We are not lawyers, and this is not legal advice. It is what we read, with links, in December 2026, so that you can check it and ask someone who may answer. Rules change.

## Publishing the program

Publishing a method and code with invented examples names no company and no price for one. We found no rule that treats that as a recommendation. That is our reading, not a ruling.

## Running it yourself, for yourself

The program judges real companies and works out prices for them. As long as that happens on your own computer and only you see it, nobody is recommending anything to anybody:

- The EU's rules on recommendations are about information "intended for distribution channels or for the public" ([Article 3(1)(35)](https://www.legislation.gov.uk/eur/2014/596/article/3/adopted/data.htm)).
- *Investment advice* in Germany and the EU is a **personal** recommendation: it rests on an evaluation of the investor's circumstances, or is presented as suitable for that person, and it names a certain instrument ([BaFin on automated advice](https://bafin.de/EN/Aufsicht/FinTech/Geschaeftsmodelle/BeratungsHandelssysteme/BeratungsHandelssysteme_node_en.html)). BaFin's page speaks of firms that run such a service, not of a program that somebody runs for themselves. We found nothing from BaFin on that case.
- That is why this program never asks about you. **Keep it that way when you change it.** A question like "how much do you earn?" or a sentence like "this fits you" turns a sieve into advice, and running it for others as a service then takes a licence, whether a person or a machine does the thinking.
- European and American authorities both warn about leaning on such tools: ESMA on [AI for investing](https://www.esma.europa.eu/sites/default/files/2025-03/ESMA_Warning_on_the_use_of_AI_-_EN.pdf), the SEC and FINRA on [automated investment tools](https://www.investor.gov/news-alerts/investor-alerts/investor-alert-automated-investment-tools), whose assumptions may be wrong or not fit you.

What you hand to an AI goes to whoever runs it. The program sends it public reports, its own sums and the first reader's answers, and nothing about you or your money.

## Publishing a list of companies with prices

**European Union.** The Market Abuse Regulation (596/2014) covers *investment recommendations*: information "recommending or suggesting an investment strategy, explicitly or implicitly", about a share or its company, "including any opinion as to the present or future value or price", meant for the public ([Article 3(1)(34) and (35)](https://www.legislation.gov.uk/eur/2014/596/article/3/adopted/data.htm)). For people outside the trade it takes a direct proposal to buy, sell or hold; a public list that says "buy below 85" comes close to that. The European authority's own words are "Anyone can produce investment recommendations!", with fines of up to EUR 500,000 for a person who breaks these rules, depending on the country ([warning of February 2024](https://www.esma.europa.eu/sites/default/files/2024-02/ESMA74-1103241886-912_Warnings_on_Social_Media_and_Investment_Recommendations.pdf)).

What everyone who makes one has to do ([Article 20](https://www.legislation.gov.uk/eur/2014/596/article/20/adopted/data.htm), [Regulation 2016/958](https://www.legislation.gov.uk/eur/2016/958/data.html), Articles 2, 3 and 5): say who you are, keep facts apart from opinion, name the sources, mark forecasts and their assumptions, give date and time, and disclose every interest that could colour it, your own holdings first.

Professionals, and people who keep doing this while presenting themselves as knowing finance, have to do more (Articles 4 and 6): the method and its assumptions, a risk warning that shows how the result moves, how often it's updated, the recommendations of the last twelve months, and holdings above 0.5% of the company. Someone who keeps a public list for years may well count as one of them.

The links go to a plain copy of the text as first adopted. The current text is on [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2014/596).

**Germany.** Who does this as a business has to register with BaFin first ([WpHG § 86](https://www.gesetze-im-internet.de/wphg/__86.html)). Personal advice to one person about one share needs a licence; a page that says the same to everyone is generally not that ([BaFin on investment advice](https://www.bafin.de/SharedDocs/Veroeffentlichungen/DE/Merkblatt/mb_250210_anlageberatung.html)). So never answer "should *I* buy this?".

**United States.** Advice in a regular publication that is the same for every reader is left out of the adviser rules ([Advisers Act, 202(a)(11)(D)](https://www.law.cornell.edu/uscode/text/15/80b-2), [Lowe v. SEC](https://www.law.cornell.edu/supremecourt/text/472/181)). Being paid to praise a share without saying so is unlawful. Fraud rules hold for everyone.

## Data

| Source | What we use | May it be passed on? |
| --- | --- | --- |
| [SEC EDGAR](https://www.sec.gov/about/webmaster-frequently-asked-questions) | Company reports and their figures | Yes. The SEC asks automated programs to say who they are and to stay under 10 requests a second |
| [US Treasury](https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve) | 10-year yield | US government data |
| [New York Fed](https://www.newyorkfed.org/privacy/termsofuse) | Federal funds rate | Yes, with its notice. The New York Fed does not endorse this program |
| [European Central Bank](https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html) | Exchange rates | Yes, naming the ECB as the source |
| [Alpaca](https://files.alpaca.markets/disclosures/library/TermsAndConditions.pdf) | Share prices, with your own free account | No. For your own use only |

Yahoo Finance is not used: [its terms](https://legal.yahoo.com/ie/en/yahoo/terms/otos/index.html) don't allow automated access.
