const delay = (ms) => new Promise((r) => setTimeout(r, ms));

export async function generateDocuments(payload) {
	await delay(1500);
	return {
		ok: true,
		documents: [{ id: "doc-1", title: "Лицензионное соглашение", url: "/sample.pdf" }],
	};
}

export async function confirmSigning(payload) {
	await delay(1200);
	return {
		ok: true,
		signedDocumentUrl: "/sample.pdf",
		signedAt: new Date().toISOString(),
	};
}
