LOAD CSV WITH HEADERS FROM 'file:///nodes.csv' AS row
MERGE (:Account {id: toInteger(row.id)});

LOAD CSV WITH HEADERS FROM 'file:///edges.csv' AS row
MATCH (a:Account {id: toInteger(row.src)}), (b:Account {id: toInteger(row.dst)})
MERGE (a)-[r:FLAGGED {row_id: toInteger(row.row_id)}]->(b)
SET r.component = toInteger(row.component);
