import threading
from typing import Optional, Dict, Any, List


class SimulationState:
    def __init__(self):
        self._lock = threading.Lock()
        self._council_running: bool = False
        self._latest_story: Optional[Dict[str, Any]] = None
        self._history: List[Dict[str, Any]] = []
        self._message_history: List[Dict[str, Any]] = []

    @property
    def council_running(self) -> bool:
        with self._lock:
            return self._council_running

    @council_running.setter
    def council_running(self, val: bool):
        with self._lock:
            self._council_running = bool(val)

    def acquire_lock(self) -> bool:
        with self._lock:
            if self._council_running:
                return False
            self._council_running = True
            return True

    def acquire(self) -> bool:
        return self.acquire_lock()

    def release_lock(self):
        with self._lock:
            self._council_running = False

    def release(self):
        self.release_lock()

    def is_running(self) -> bool:
        with self._lock:
            return self._council_running

    def set_running(self, val: bool = True):
        with self._lock:
            self._council_running = bool(val)

    def set_latest_story(self, story: Optional[Dict[str, Any]]):
        with self._lock:
            self._latest_story = story
            if story:
                self._history.append(story)

    def set_story(self, story: Optional[Dict[str, Any]]):
        self.set_latest_story(story)

    def get_latest_story(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return self._latest_story

    def get_story(self) -> Optional[Dict[str, Any]]:
        return self.get_latest_story()

    def add_history_entry(self, entry: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(entry, dict):
            return {}
        with self._lock:
            entry_id = str(entry.get("id") or "")
            entry = dict(entry)
            if entry_id:
                entry["id"] = entry_id
                self._message_history = [e for e in self._message_history if e.get("id") != entry_id]
            self._message_history.insert(0, dict(entry))
            if len(self._message_history) > 100:
                self._message_history = self._message_history[:100]
            return dict(entry)

    def update_history_entry(self, entry_id: str, **updates: Any) -> Optional[Dict[str, Any]]:
        if not entry_id:
            return None
        with self._lock:
            for item in self._message_history:
                if item.get("id") == entry_id:
                    item.update({k: v for k, v in updates.items() if v is not None})
                    return dict(item)
            return None

    def get_history(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._message_history]

    def delete_history_entry(self, entry_id: str) -> bool:
        if not entry_id:
            return False
        with self._lock:
            before = len(self._message_history)
            self._message_history = [item for item in self._message_history if item.get("id") != entry_id]
            return len(self._message_history) < before

    def reset(self):
        with self._lock:
            self._council_running = False
            self._latest_story = None
            self._history.clear()
