// 외부 페이지로 이동 (소셜 로그인 공급사) — 테스트에서 가로챌 수 있게 객체로
export const nav = {
  assign(url: string) {
    window.location.assign(url)
  },
}
