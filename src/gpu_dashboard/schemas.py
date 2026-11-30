from enum import StrEnum


class GPUStatus(StrEnum):
    ACTIVE = "ACTIVE"
    OCCUPIED = "OCCUPIED"
    IDLE = "IDLE"
    UNKNOWN = "UNKNOWN"


GPU_STATUS_LABELS = {
    GPUStatus.ACTIVE: "사용 중",
    GPUStatus.OCCUPIED: "메모리 점유 중",
    GPUStatus.IDLE: "사용 가능",
    GPUStatus.UNKNOWN: "확인 불가",
}


SERVER_STATUS_LABELS = {
    "ONLINE": "정상 연결",
    "DISABLED": "연결 준비 중",
    "TIMEOUT": "응답 시간 초과",
    "SSH_UNREACHABLE": "서버 연결 실패",
    "GPU_QUERY_FAILED": "GPU 조회 실패",
    "PROCESS_QUERY_FAILED": "프로세스 조회 실패",
    "GPU_COUNT_MISMATCH": "GPU 수량 불일치",
}
