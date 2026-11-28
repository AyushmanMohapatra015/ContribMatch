import math


def metrics(ranking, labels):
    if len(set(ranking)) != len(ranking) or set(ranking) != set(labels):
        raise ValueError('Rank every judged candidate exactly once')
    if any(type(value) is not int or not 0 <= value <= 3 for value in labels.values()):
        raise ValueError('All candidates require integer human labels 0..3')
    gains = [labels[item] for item in ranking]
    def dcg(values):
        return sum((2**value-1)/math.log2(rank+2) for rank,value in enumerate(values[:10]))
    ideal=dcg(sorted(gains,reverse=True))
    reciprocal=next((1/(rank+1) for rank,value in enumerate(gains[:10]) if value>=2),0.0)
    return {'ndcg@10':dcg(gains)/ideal if ideal else 0.0,
            'mrr@10':reciprocal,'hit@5':float(any(value>=2 for value in gains[:5]))}
