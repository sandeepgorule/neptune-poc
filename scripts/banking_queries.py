"""Customer / account relationship queries on the banking sample (data/banking).

Model:
  (Customer)-[PRIMARY_HOLDER_OF | SUPP_HOLDER_OF | JOINT_HOLDER_OF |
              CO_BORROWER_OF | GUARANTOR_OF | NOMINEE_OF {status, since, until}]->(Account {category})
  (Account)-[HAS_CARD]->(Card)<-[CARDHOLDER_OF]-(Customer)
  (Card)-[REPLACES]->(Card)
  (Account)-[REPAYS_FROM | SECURED_BY]->(Account)

Account.category: CRD credit card, LON loan, MTG mortgage, CSA current/savings, TDA term deposit.

Usage:  python scripts/load_csv.py --reset --data data/banking
        python scripts/banking_queries.py
"""
from gremlin_python.process.graph_traversal import __
from gremlin_python.process.traversal import P, T

from connection import connect
from queries import show as _show


def show(title, gremlin_text, result):
    _show(title, gremlin_text, result if result not in ([], {}) else "(none)")


def sum_or_zero(t):
    """sum() of nothing yields nothing, and project() then drops the key. Default it to 0."""
    return __.coalesce(t.sum_(), __.constant(0))

ROLES = ["PRIMARY_HOLDER_OF", "SUPP_HOLDER_OF", "JOINT_HOLDER_OF",
         "CO_BORROWER_OF", "GUARANTOR_OF", "NOMINEE_OF"]

# Which roles each category allows. The graph won't enforce this, so the loader or a check query must.
ALLOWED = {
    "SUPP_HOLDER_OF": ["CRD"],
    "CO_BORROWER_OF": ["LON", "MTG"],
    "GUARANTOR_OF":   ["LON", "MTG"],
    "JOINT_HOLDER_OF": ["CSA", "TDA"],
    "NOMINEE_OF":     ["CSA", "TDA"],
}


def active_out(*labels):
    """Follow only active relationship edges outward. Closed edges stay in the graph as history."""
    return __.out_e(*labels).has("status", "active").in_v()


def active_in(*labels):
    return __.in_e(*labels).has("status", "active").out_v()


def main():
    g, conn = connect()
    try:
        # 1. Portfolio shape
        show("Accounts per category",
             "g.V().hasLabel('Account').groupCount().by('category')",
             g.V().has_label("Account").group_count().by("category").next())

        # 2. Customer 360: every active relationship, with category and role
        show("Customer 360 for Anita (cust:A)",
             "g.V('cust:A').outE(ROLES).has('status','active')"
             ".project('account','category','product','role')...",
             g.V("cust:A").out_e(*ROLES).has("status", "active")
              .project("account", "category", "product", "role")
              .by(__.in_v().id_()).by(__.in_v().values("category")).by(__.in_v().values("product")).by(T.label)
              .order().by(__.select("category")).to_list())

        # 3. Who is on an account, whatever its category
        for acct in ["acct:CRD-1003", "acct:MTG-3001", "acct:CSA-4002"]:
            show(f"Parties on {acct}",
                 f"g.V('{acct}').inE(ROLES).has('status','active').project('customer','role')...",
                 g.V(acct).in_e(*ROLES).has("status", "active")
                  .project("customer", "role").by(__.out_v().values("name")).by(T.label).to_list())

        # 4. Your original question: primary somewhere AND supp elsewhere
        show("Customers who are a credit-card primary and also a supp on another card",
             "g.V().hasLabel('Customer').where(active_out('PRIMARY_HOLDER_OF').has('category','CRD'))"
             ".where(active_out('SUPP_HOLDER_OF'))",
             g.V().has_label("Customer")
              .where(active_out("PRIMARY_HOLDER_OF").has("category", "CRD"))
              .where(active_out("SUPP_HOLDER_OF")).values("name").to_list())

        # 5. Cards: who got which card on an account
        show("Cards on acct:CRD-1003 and who holds each",
             "g.V('acct:CRD-1003').out('HAS_CARD').project('card','holder','type','status')...",
             g.V("acct:CRD-1003").out("HAS_CARD")
              .project("card", "holder", "type", "status")
              .by(T.id).by(__.in_("CARDHOLDER_OF").values("name").fold()).by("card_type").by("status")
              .order().by(__.select("card")).to_list())

        show("Replacement history of Chitra's basic card",
             "g.V('card:1003-04').repeat(out('REPLACES')).emit().path().by(id)",
             [list(p) for p in g.V("card:1003-04").repeat(__.out("REPLACES")).emit().path().by(T.id).to_list()])

        # 6. Credit exposure per customer
        #    Direct = primary or co-borrower on active credit products (CRD counts its limit,
        #    LON/MTG count the outstanding balance). Supps are not liable. Guarantees are contingent.
        lending = P.within("CRD", "LON", "MTG")
        exposure = (__.choose(__.has("category", "CRD"), __.values("credit_limit"), __.values("outstanding")))
        show("Direct and contingent exposure per customer",
             "project('direct','contingent') over PRIMARY_HOLDER_OF/CO_BORROWER_OF vs GUARANTOR_OF",
             g.V().has_label("Customer").project("customer", "direct", "contingent")
              .by("name")
              .by(sum_or_zero(active_out("PRIMARY_HOLDER_OF", "CO_BORROWER_OF")
                              .has("status", "active").has("category", lending).map(exposure)))
              .by(sum_or_zero(active_out("GUARANTOR_OF").has("status", "active").values("outstanding")))
              .order().by(__.select("customer"))
              .to_list())

        # 7. Cross-product links
        show("Which accounts auto-debit from acct:CSA-4001",
             "g.V('acct:CSA-4001').in('REPAYS_FROM').project('account','category')",
             g.V("acct:CSA-4001").in_("REPAYS_FROM").project("account", "category")
              .by(T.id).by("category").to_list())

        show("Loans secured by a deposit, with the deposit's nominee",
             "g.V().hasLabel('Account').has('category','LON').as('loan').out('SECURED_BY').as('td')...",
             g.V().has_label("Account").has("category", "LON").as_("loan")
              .out("SECURED_BY").as_("td")
              .project("loan", "borrower", "collateral", "collateral_balance", "nominee")
              .by(__.select("loan").id_())
              .by(__.select("loan").in_("PRIMARY_HOLDER_OF").values("name").fold())
              .by(T.id).by("balance")
              .by(__.in_("NOMINEE_OF").values("name").fold()).to_list())

        # 8. Cross-sell: holds deposits but has no credit card of their own
        show("Depositors (CSA/TDA) with no credit card",
             "g.V().hasLabel('Customer').where(active_out(ROLES).has('category',within('CSA','TDA')))"
             ".not(active_out('PRIMARY_HOLDER_OF','SUPP_HOLDER_OF').has('category','CRD'))",
             g.V().has_label("Customer")
              .where(active_out(*ROLES).has("category", P.within("CSA", "TDA")))
              .not_(active_out("PRIMARY_HOLDER_OF", "SUPP_HOLDER_OF").has("category", "CRD"))
              .values("name").order().to_list())

        # 9. Relationship network: everyone linked to Anita through any shared account, up to 2 account hops
        show("Customers linked to Anita through shared accounts (any category, 2 account hops)",
             "g.V('cust:A').repeat(bothE(ROLES).has('status','active').otherV().simplePath())"
             ".emit(hasLabel('Customer')).times(4).dedup()",
             sorted(g.V("cust:A").repeat(__.both_e(*ROLES).has("status", "active").other_v().simple_path())
                    .emit(__.has_label("Customer")).times(4).dedup().values("name").to_list()))

        # 10. Data-quality checks. Every one should return [].
        show("CHECK active accounts without exactly one active primary",
             "g.V().hasLabel('Account').has('status','active').where(inE('PRIMARY_HOLDER_OF').has('status','active').count().is(neq(1)))",
             g.V().has_label("Account").has("status", "active")
              .where(__.in_e("PRIMARY_HOLDER_OF").has("status", "active").count().is_(P.neq(1)))
              .id_().to_list())

        bad = []
        for role, cats in ALLOWED.items():
            bad += g.E().has_label(role).where(__.in_v().not_(__.has("category", P.within(*cats)))).id_().to_list()
        show("CHECK roles used on a category that doesn't allow them",
             "g.E().hasLabel(role).where(inV().not(has('category', within(allowed))))",
             bad)

        show("CHECK cards whose holder is not a party on the card's account",
             "g.V().hasLabel('Card').as('c').in('CARDHOLDER_OF').as('h').select('c').in('HAS_CARD')"
             ".not(in(ROLES).where(eq('h'))).select('c').id()",
             g.V().has_label("Card").as_("c").in_("CARDHOLDER_OF").as_("h")
              .select("c").in_("HAS_CARD")
              .not_(__.in_(*ROLES).where(P.eq("h")))
              .select("c").id_().to_list())
    finally:
        conn.close()


if __name__ == "__main__":
    main()
