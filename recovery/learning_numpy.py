"""Meshmelt NumPy pilot adapted from project-owned Spatial Lab training code.

Source: research/brep_learning_v0/model.py, SHA256: 8baa3bfcb280ff34d06b656b7294c7cdb069d22762271c17661b0859a2ca4a55
Runtime-only GeneralTrainedModel forward pass and broadcast matrix product. Private training and evaluation code are excluded.
Removes all Spatial Lab imports and exact-CAD surface gates. No external data
or weights copied. User-authorized independent source adaptation.
"""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np

@dataclass
class GeneralTrainedModel:
    mean: np.ndarray
    std: np.ndarray
    w1: np.ndarray
    b1: np.ndarray
    w2: np.ndarray
    b2: np.ndarray

    def predict_with_confidence(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        normalized = (x - self.mean) / self.std
        hidden = np.maximum(_mm(normalized, self.w1) + self.b1, 0.0)
        logits = _mm(hidden, self.w2) + self.b2
        logits -= logits.max(axis=1, keepdims=True)
        probabilities = np.exp(logits)
        probabilities /= probabilities.sum(axis=1, keepdims=True)
        return (np.argmax(probabilities, axis=1), np.max(probabilities, axis=1))

def _mm(left: np.ndarray, right: np.ndarray) -> np.ndarray:
    """Small-matrix product without the optional BLAS runtime.

    The project's Windows OCP environment can contain a BLAS build that stalls
    on matrix multiplication. Pilot tensors are intentionally small, so a
    broadcasted NumPy reduction is reliable and keeps the run dependency-light.
    """
    return np.sum(left[:, :, None] * right[None, :, :], axis=1)
