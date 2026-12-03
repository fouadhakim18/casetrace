"""Page-preserving retrieval: BM25, lexical TF-IDF vectors in FAISS, and their fusion.

Local vectors are lexical (hashed TF-IDF), explicitly NOT neural embeddings. The two
rankers fail differently — BM25 rewards rare exact terms, cosine similarity rewards
overall vocabulary overlap — so their rankings are merged with reciprocal rank fusion.
"""
import hashlib
import math
import re
import unicodedata

import faiss
import numpy as np

DIMENSIONS = 2048
METHODS = ('fusion', 'bm25', 'lexical')


def tokens(text):
    """Lower-cased, accent-free word tokens (so "règlement" matches "reglement")."""
    text = unicodedata.normalize('NFKD', text.casefold()).encode('ascii', 'ignore').decode()
    return re.findall(r'\w+', text)


class Index:
    def __init__(self, documents, method='bm25', chunk_size=1100, stride=850):
        if method not in METHODS:
            raise ValueError(f'Unknown retrieval method {method!r}.')
        self.method = method
        self.chunks = []
        for doc in documents:
            for page in doc['pages']:
                text = page['text']
                for start in range(0, len(text), stride):
                    chunk = text[start:start + chunk_size]
                    if chunk.strip():
                        self.chunks.append({'document_id': doc['id'], 'name': doc['name'], 'page': page['number'], 'text': chunk})
        if not self.chunks:
            raise ValueError('No document text to index.')

        self.tokenised = [tokens(c['text']) for c in self.chunks]
        n = len(self.chunks)
        self.df = {}
        for words in self.tokenised:
            for word in set(words):
                self.df[word] = self.df.get(word, 0) + 1
        self.idf = {word: math.log((1 + n) / (1 + df)) + 1 for word, df in self.df.items()}
        self.mean_length = sum(len(w) for w in self.tokenised) / n

        matrix = self._vectors(self.tokenised)
        self.faiss = faiss.IndexFlatIP(DIMENSIONS)
        self.faiss.add(matrix)

    # ---- lexical vectors
    def _vectors(self, tokenised):
        matrix = np.zeros((len(tokenised), DIMENSIONS), dtype='float32')
        for row, words in enumerate(tokenised):
            for word in words:
                column = int.from_bytes(hashlib.blake2b(word.encode(), digest_size=4).digest(), 'little') % DIMENSIONS
                matrix[row, column] += self.idf.get(word, 1)
        faiss.normalize_L2(matrix)
        return matrix

    def _rank_lexical(self, query):
        scores, ids = self.faiss.search(self._vectors([tokens(query)]), len(self.chunks))
        return [(int(i), float(s)) for i, s in zip(ids[0], scores[0]) if i >= 0]

    # ---- BM25 (Okapi, k1=1.5, b=0.75)
    def _rank_bm25(self, query, k1=1.5, b=0.75):
        n, scores = len(self.chunks), []
        for i, words in enumerate(self.tokenised):
            score = 0.0
            for word in set(tokens(query)):
                tf = words.count(word)
                if tf:
                    idf = math.log(1 + (n - self.df[word] + 0.5) / (self.df[word] + 0.5))
                    score += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * len(words) / self.mean_length))
            scores.append((i, score))
        return sorted(scores, key=lambda item: -item[1])

    def search(self, query, k=5):
        if self.method == 'lexical':
            ranked = self._rank_lexical(query)
        elif self.method == 'bm25':
            ranked = self._rank_bm25(query)
        else:  # reciprocal rank fusion of both rankings
            fused = {}
            for ranking in (self._rank_lexical(query), self._rank_bm25(query)):
                for rank, (i, _) in enumerate(ranking):
                    fused[i] = fused.get(i, 0.0) + 1.0 / (60 + rank + 1)
            ranked = sorted(fused.items(), key=lambda item: -item[1])
        return [dict(self.chunks[i], score=round(score, 4)) for i, score in ranked[:k]]
