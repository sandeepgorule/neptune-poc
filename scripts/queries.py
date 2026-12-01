"""A guided tour of Gremlin on the air-routes sample, ordered from basic to more advanced.
Every query here is valid on Amazon Neptune.

Usage:  python scripts/queries.py
"""
from gremlin_python.process.graph_traversal import __
from gremlin_python.process.traversal import Cardinality, Order, P, T

from connection import connect


def show(title, gremlin_text, result):
    print(f"\n=== {title}\n    {gremlin_text}")
    if isinstance(result, list):
        for r in result:
            print("   ", r)
    else:
        print("   ", result)


def main():
    g, conn = connect()
    try:
        # 1. Basics: counting and grouping
        show("Element counts by label",
             "g.V().groupCount().by(label)",
             g.V().group_count().by(T.label).next())

        show("Edge counts by label",
             "g.E().groupCount().by(label)",
             g.E().group_count().by(T.label).next())
        show("Airports per country",
             "g.V().hasLabel('airport').groupCount().by('country')",
             g.V().has_label('airport').group_count().by('country').next())
        show("Airports per number of runways",
             "g.V().hasLabel('airport').groupCount().by('runways')",
             g.V().has_label('airport').group_count().by('runways').next())
        


        # 2. Look up one vertex by ID. The fastest lookup on Neptune; always prefer it to a property filter.
        show("Fetch TPA with all properties",
             "g.V('TPA').elementMap()",
             g.V("TPA").element_map().next())

        show("Fetch BOM with all properties",
                     "g.V('BOM').elementMap()",
                     g.V("BOM").element_map().next())

        # 3. Property filters
        show("Airports with 5+ runways",
             "g.V().hasLabel('airport').has('runways', gte(5)).values('code')",
             g.V().has_label("airport").has("runways", P.gte(5)).values("code").to_list())

        # 4. One hop: neighbours
        show("Non-stop destinations from TPA",
             "g.V('TPA').out('route').values('code')",
             sorted(g.V("TPA").out("route").values("code").to_list()))

        # 5. Edge properties: filter on the edge, then step to the vertex
        show("Routes out of JFK longer than 5,000 miles",
             "g.V('JFK').outE('route').has('dist', gt(5000)).project('to','miles')...",
             g.V("JFK").out_e("route").has("dist", P.gt(5000))
              .project("to", "miles").by(__.in_v().values("code")).by("dist")
              .order().by(__.select("miles"), Order.desc).to_list())

        # 6. Two hops, excluding where we started and direct flights
        show("Reachable from TPA with exactly one stop (and not non-stop)",
             "g.V('TPA').as('a').out('route').aggregate('d').out('route')"
             ".where(neq('a')).where(without('d')).dedup().values('code')",
             sorted(g.V("TPA").as_("a").out("route").aggregate("direct").out("route")
                    .where(P.neq("a")).where(P.without("direct")).dedup().values("code").to_list()))

        # 7. Paths: every one-stop route TPA -> BLR
        show("TPA to BLR with one stop (all options)",
             "g.V('TPA').out('route').out('route').hasId('BLR').path().by('code')",
             [list(p) for p in g.V("TPA").out("route").out("route").has_id("BLR").path().by("code").to_list()])

        # 8. Shortest path by number of hops, with cycle protection
        show("Fewest hops TPA -> SIN (first 3 found)",
             "g.V('TPA').repeat(out('route').simplePath()).until(hasId('SIN')).limit(3).path().by('code')",
             [list(p) for p in g.V("TPA").repeat(__.out("route").simple_path())
              .until(__.has_id("SIN")).limit(3).path().by("code").to_list()])

        # 9. Weighted: total distance of 1-stop TPA -> DEL itineraries, shortest first
        show("TPA -> DEL one-stop itineraries ranked by total miles",
             "g.V('TPA').outE('route').inV().outE('route').inV().hasId('DEL').path()"
             ".project('via','miles')...",
             g.V("TPA").out_e("route").in_v().out_e("route").in_v().has_id("DEL").path()
              .project("via", "miles")
              .by(__.unfold().has_label("airport").values("code").fold())
              .by(__.unfold().has_label("route").values("dist").sum_())
              .order().by(__.select("miles")).to_list())

        # 10. Aggregation across the graph: hub ranking by out-degree
        show("Top 5 hubs by number of routes",
             "g.V().hasLabel('airport').project('code','routes').by('code').by(outE('route').count())"
             ".order().by(select('routes'), desc).limit(5)",
             g.V().has_label("airport").project("code", "routes").by("code").by(__.out_e("route").count())
              .order().by(__.select("routes"), Order.desc).limit(5).to_list())

        # 11. Traverse a different relationship type: country -> airports
        show("Airports per country",
             "g.V().hasLabel('country').project('country','airports').by('name').by(out('contains').count())",
             g.V().has_label("country").project("country", "airports").by("name")
              .by(__.out("contains").count()).order().by(__.select("airports"), Order.desc).to_list())

        # 12. Neptune gotcha: SET cardinality. Adding a value without single() accumulates it.
        g.V("TPA").property("tag", "florida").property("tag", "gulf-coast").iterate()
        show("SET cardinality: two property() calls -> two values",
             "g.V('TPA').property('tag','florida').property('tag','gulf-coast'); g.V('TPA').values('tag')",
             sorted(g.V("TPA").values("tag").to_list()))
        g.V("TPA").property(Cardinality.single, "tag", "florida").iterate()
        show("...use property(single, ...) to replace instead",
             "g.V('TPA').property(single,'tag','florida'); g.V('TPA').values('tag')",
             g.V("TPA").values("tag").to_list())
        g.V("TPA").properties("tag").drop().iterate()  # clean up so the demo is repeatable

        # 13. Write + read in one traversal: add a route, query it, remove it
        g.V("TPA").add_e("route").to(__.V("BLR")).property(T.id, "route-TPA-BLR-test").property("dist", 9200).iterate()
        show("Add a hypothetical TPA -> BLR non-stop, then check it",
             "g.V('TPA').addE('route').to(V('BLR')).property(id,'route-TPA-BLR-test').property('dist',9200)",
             g.E("route-TPA-BLR-test").project("from", "to", "dist")
              .by(__.out_v().values("code")).by(__.in_v().values("code")).by("dist").next())
        g.E("route-TPA-BLR-test").drop().iterate()
    finally:
        conn.close()


if __name__ == "__main__":
    main()
