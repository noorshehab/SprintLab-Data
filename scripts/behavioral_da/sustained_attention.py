"""Sustained attention thresholds.

Metric (same function the engine uses, services/behavioral_diagnosis/
behavioral_diagnosis.py::match_focus_spans): per match, how far into the
match the student gets before their error rate within that match starts
rising for good (the answers before the final unbroken run of errors), minus
the span a student with the same accuracy and no fading would reach by
chance. Averaged over the student's matches. Lower is worse; 0 = no fading.

The training responses carry no match ids, so each student's answers (one
row per answered question, in time order) are cut into consecutive blocks
of MATCH_LENGTH (10, the product's match size); a short final block is
dropped. The threshold is the mean/std over the lowest quartile of students,
the population definition the other behavioral thresholds use.

Usage:
    python scripts/behavioral_da/sustained_attention.py [--training-set CSV]
        [--out-dir DIR] [--no-plot]
TRAINING_SET / EXPERIMENT_OUTPUTS in .env are the defaults.
"""
import argparse
import os
import sys

import numpy as np
import pandas as pd
from dotenv import load_dotenv

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from services.behavioral_diagnosis.behavioral_diagnosis import (  # noqa: E402
    MATCH_LENGTH, match_focus_spans)

load_dotenv()


def calculate_sustained_attention(df):
    """One row per student: mean focus span vs chance, error rate, matches."""
    # the file has one row per (question, concept); the engine sees one
    # answer per question
    df = (df.drop_duplicates(['uid', 'questions', 'timestamps'])
            .sort_values(['uid', 'timestamps'], kind='stable')
            .reset_index(drop=True))
    df['error'] = 1 - df['responses']

    rows = []
    for uid, g in df.groupby('uid', sort=False):
        errors = g['error'].astype(int).tolist()
        blocks = [errors[i:i + MATCH_LENGTH]
                  for i in range(0, len(errors) - MATCH_LENGTH + 1, MATCH_LENGTH)]
        if not blocks:
            continue
        error_rate = float(np.mean([e for b in blocks for e in b]))
        spans = match_focus_spans(blocks, error_rate)
        rows.append({'uid': uid, 'focus_span_vs_chance': float(np.mean(spans)),
                     'error_rate': error_rate, 'matches': len(blocks)})
    return pd.DataFrame(rows)


def lowest_quartile_statistics(sustained_attention):
    col = sustained_attention['focus_span_vs_chance']
    quartile = pd.qcut(col.rank(method='first'), q=4, labels=['Q1', 'Q2', 'Q3', 'Q4'])
    worst = col[quartile == 'Q1']
    return {'mean': worst.mean(), 'std': worst.std(),
            'median': worst.median(), 'count': len(worst)}


def plot(sustained_attention, path):
    import matplotlib.pyplot as plt
    import seaborn as sns
    fig, axes = plt.subplots(1, 2, figsize=(14, 5))
    sns.histplot(sustained_attention['focus_span_vs_chance'], bins=40, kde=True,
                 ax=axes[0], color='steelblue')
    axes[0].set_xlabel('Focus span vs chance (questions)')
    axes[0].set_ylabel('Number of students')
    axes[0].set_title('Sustained attention per student')
    axes[1].scatter(sustained_attention['error_rate'],
                    sustained_attention['focus_span_vs_chance'], alpha=0.3, s=8, color='purple')
    axes[1].set_xlabel('Error rate')
    axes[1].set_ylabel('Focus span vs chance')
    axes[1].set_title('Attention is measured independently of accuracy')
    for ax in axes:
        ax.grid(True, alpha=0.3)
    plt.tight_layout()
    plt.savefig(path, dpi=300, bbox_inches='tight')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--training-set', default=os.getenv('TRAINING_SET'))
    parser.add_argument('--out-dir', default=os.getenv('EXPERIMENT_OUTPUTS'))
    parser.add_argument('--no-plot', action='store_true')
    args = parser.parse_args(argv)
    if not args.training_set:
        parser.error('no training set: pass --training-set or set TRAINING_SET')

    responses = pd.read_csv(args.training_set)
    sustained_attention = calculate_sustained_attention(responses)

    print('\n=== Summary Statistics ===')
    print(sustained_attention[['focus_span_vs_chance', 'error_rate', 'matches']].describe())
    print('correlation with error rate:',
          round(sustained_attention['focus_span_vs_chance'].corr(sustained_attention['error_rate']), 3))

    statistics = lowest_quartile_statistics(sustained_attention)
    print('\nlowest quartile:', statistics)

    if args.out_dir:
        os.makedirs(args.out_dir, exist_ok=True)
        pd.DataFrame([statistics]).to_csv(
            os.path.join(args.out_dir, 'sustained_attention_statistics.csv'), index=False)
        if not args.no_plot:
            plot(sustained_attention, os.path.join(args.out_dir, 'sustained_attention_metrics.png'))
    return statistics


if __name__ == '__main__':
    main()
