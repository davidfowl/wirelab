"""Independent expected sets for checking TLC output and driving socket fixtures."""
def pipeline():
    return {(103,)*i+(200,)+(103,)*j+(204,) for i in range(3) for j in range(3-i)}

def uploads(extra):
    return {(417,)} | {hint+((100,) if extra else ())+origin
                       for hint in [(),(103,)] for origin in [(417,),(100,200)]}

def reuse():
    return {(limit,closing,'reuse' if limit==4 and not closing else 'drop')
            for limit in range(5) for closing in (False,True)}

def switches():
    return {(kind,reply,reply in accepted) for kind,accepted in
            [('connect',{'2xx','advertised'}),('upgrade',{'selected'}),('ordinary',set())]
            for reply in ('2xx','selected','other','403','advertised')}

def framing():
    return {(a,b,n) for a in ('fixed','chunks') for b in ('fixed','chunks') for n in range(3)}
