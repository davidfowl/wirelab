"""Read the state graph TLC writes with -dump dot."""
from collections import Counter
import re

def load(path):
    """Return each state's label, the edges and the initial states.

    When it checks liveness, TLC 1.7.4 also draws one stuttering edge from
    every state to itself. Remove exactly one per state, so a loop that the
    model takes itself stays in the graph."""
    nodes,edges,initial={},[],[]
    for line in path.read_text().splitlines():
        edge=re.match(r'^(-?\d+) -> (-?\d+) ',line)
        if edge:
            edges.append(edge.groups())
            continue
        node=re.match(r'^(-?\d+) \[label="((?:[^"\\]|\\.)*)"(.*)',line)
        if not node: continue
        key,label,style=node.groups()
        if key in nodes: raise ValueError('repeated state '+key)
        nodes[key]=dict(re.findall(r'(\w+) = ([^\n]+)',label.replace('\\n','\n').replace('\\"','')))
        if 'style = filled' in style: initial.append(key)
    extra=Counter((key,key) for key in nodes)
    if extra-Counter(edges): raise ValueError('a state has no stuttering edge')
    for loop in extra: edges.remove(loop)
    return nodes,edges,initial
