"""Inference-only CPU PrRoIPooling using exact bilinear-basis integrals.

The upstream CUDA implementation integrates bilinear interpolation in each bin.
This implementation uses separable triangular basis integrals, with zero padding
at feature boundaries, the same coordinate convention and no half-pixel shift.
"""
import torch


def _hat_cdf(t):
    return torch.where(t <= -1, 0.0, torch.where(t < 0, .5 * (t + 1).square(),
           torch.where(t < 1, 1 - .5 * (1 - t).square(), 1.0)))


def _weights(start, end, bins, size):
    step = (end - start).clamp_min(0) / bins
    edges = start[:, None] + step[:, None] * torch.arange(bins + 1, device=start.device)
    t = edges[:, :, None] - torch.arange(size, device=start.device)[None, None, :]
    cdf = _hat_cdf(t)
    values = cdf[:, 1:] - cdf[:, :-1]
    return torch.where(step[:, None, None] > 0, values / step[:, None, None].clamp_min(1e-12), 0)


def prroi_pool2d(features, rois, pooled_height, pooled_width, spatial_scale):
    rois = rois.to(features)
    coords = rois[:, 1:] * spatial_scale
    wx = _weights(coords[:, 0], coords[:, 2], pooled_width, features.shape[3])
    wy = _weights(coords[:, 1], coords[:, 3], pooled_height, features.shape[2])
    outputs = features.new_zeros((len(rois), features.shape[1], pooled_height, pooled_width))
    for batch in rois[:, 0].long().unique():
        indices = (rois[:, 0].long() == batch).nonzero().flatten()
        partial = torch.einsum('nph,chw->ncpw', wy[indices], features[int(batch)])
        outputs[indices] = torch.einsum('ncpw,nqw->ncpq', partial, wx[indices])
    return outputs
