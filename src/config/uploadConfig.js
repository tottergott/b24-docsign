export const UPLOAD_CONFIG = {
  maxFiles: 10,
  maxSizeMB: 25,
  accept: {
    'text/plain': ['.txt', '.md', '.csv'],
    'application/pdf': ['.pdf'],
    'image/*': ['.png', '.jpg', '.jpeg', '.gif', '.webp'],
    'application/vnd.ms-powerpoint': ['.ppt'],
    'application/vnd.openxmlformats-officedocument.presentationml.presentation': ['.pptx'],
    'application/msword': ['.doc'],
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document': ['.docx'],
    'application/zip': ['.zip'],
    'application/x-rar-compressed': ['.rar'],
    'application/x-7z-compressed': ['.7z'],
    'application/javascript': ['.js', '.jsx', '.ts', '.tsx'],
  },
};

export const ACCEPT_EXTENSIONS = [
  '.txt', '.md', '.csv', '.pdf', '.png', '.jpg', '.jpeg', '.gif', '.webp',
  '.ppt', '.pptx', '.doc', '.docx', '.zip', '.rar', '.7z', '.js', '.jsx', '.ts', '.tsx',
];
