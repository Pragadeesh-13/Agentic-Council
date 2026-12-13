from typing import List, Dict, Any, Tuple
from app.prompts.council_prompts import format_transcript_entries


def build_round_summary_prompt(
    story: Any,
    round_label: str,
    round_transcript: Any,
) -> Tuple[List[Dict[str, str]], int]:
    title = story.get("title", "Policy Debate") if isinstance(story, dict) else str(story or "Policy Debate")
    transcript = format_transcript_entries(round_transcript)

    messages = [
        {
            "role": "system",
            "content": (
                "You are Round Summary Agent. Provide a concise, factual summary of the round in 1-3 short sentences. "
                "The original policy outranks unsupported claims in the transcript. Identify conflicting claims as claims, not facts. "
                "Synthesize the main arguments. Sentence 1: main point or outcome. Sentence 2: the most important supporting contrast or implication. "
                "Do NOT include <think>/<thought> tags, markdown, bullets, or speaker lists. Return only the summary text."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Story: {title}\nOriginal policy: {story.get('description') or story.get('summary') or ''}\nRound: {round_label}\n"
                f"Round transcript:\n{transcript}\n\n"
                "Return only the summary text."
            ),
        },
    ]
    return messages, 4096
