import copy
import math
import torch
import torch.nn as nn


class ResidualBlock(nn.Module):
    """Two-layer residual conv block with BatchNorm and SiLU."""

    def __init__(self, in_ch: int, out_ch: int):
        super().__init__()
        self.conv = nn.Sequential(
            nn.Conv2d(in_ch, out_ch, kernel_size=3, padding=1, bias=False),
            nn.BatchNorm2d(out_ch),
            nn.SiLU(inplace=True),
            nn.Conv2d(out_ch, out_ch, kernel_size=3, padding=1, bias=False),
            nn.BatchNorm2d(out_ch),
        )
        self.skip = (
            nn.Identity()
            if in_ch == out_ch
            else nn.Sequential(
                nn.Conv2d(in_ch, out_ch, kernel_size=1, bias=False),
                nn.BatchNorm2d(out_ch),
            )
        )
        self.act = nn.SiLU(inplace=True)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.act(self.conv(x) + self.skip(x))


class ResCRNN(nn.Module):
    """
    Compact Residual-CNN + 2-layer BiLSTM + CTC head for 48x224 grayscale images.
    Produces T = 56 sequence steps (4x width downsampling).
    """

    def __init__(self, num_classes: int, hidden_size: int = 160, dropout: float = 0.25):
        super().__init__()
        self.stem = nn.Sequential(
            nn.Conv2d(1, 32, kernel_size=3, stride=2, padding=1, bias=False),
            nn.BatchNorm2d(32),
            nn.SiLU(inplace=True),
            nn.Conv2d(32, 48, kernel_size=3, padding=1, bias=False),
            nn.BatchNorm2d(48),
            nn.SiLU(inplace=True),
        )
        self.stage2 = nn.Sequential(
            nn.MaxPool2d(2, 2),
            ResidualBlock(48, 96),
        )
        self.stage3 = nn.Sequential(
            nn.MaxPool2d((2, 1), (2, 1)),
            ResidualBlock(96, 160),
        )
        self.stage4 = nn.Sequential(
            nn.MaxPool2d((2, 1), (2, 1)),
            nn.Conv2d(160, 224, kernel_size=(3, 1), bias=False),
            nn.BatchNorm2d(224),
            nn.SiLU(inplace=True),
        )
        self.drop = nn.Dropout(dropout)
        self.rnn = nn.LSTM(
            input_size=224,
            hidden_size=hidden_size,
            num_layers=2,
            bidirectional=True,
            dropout=dropout,
        )
        self.norm = nn.LayerNorm(hidden_size * 2)
        self.head = nn.Linear(hidden_size * 2, num_classes)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = self.stem(x)
        x = self.stage2(x)
        x = self.stage3(x)
        x = self.stage4(x)
        x = x.squeeze(2).permute(2, 0, 1)
        x = self.drop(x)
        seq, _ = self.rnn(x)
        seq = self.norm(seq)
        seq = self.drop(seq)
        logits = self.head(seq)
        return logits.log_softmax(dim=2)


class SqueezeExcite(nn.Module):
    """Channel attention block for emphasizing stroke features."""

    def __init__(self, channels: int, reduction: int = 4):
        super().__init__()
        mid = max(8, channels // reduction)
        self.fc = nn.Sequential(
            nn.AdaptiveAvgPool2d(1),
            nn.Conv2d(channels, mid, kernel_size=1),
            nn.SiLU(inplace=True),
            nn.Conv2d(mid, channels, kernel_size=1),
            nn.Sigmoid(),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return x * self.fc(x)


class SEResidualBlock(nn.Module):
    """Residual block with Squeeze-and-Excitation attention."""

    def __init__(self, in_ch: int, out_ch: int):
        super().__init__()
        self.conv = nn.Sequential(
            nn.Conv2d(in_ch, out_ch, kernel_size=3, padding=1, bias=False),
            nn.BatchNorm2d(out_ch),
            nn.SiLU(inplace=True),
            nn.Conv2d(out_ch, out_ch, kernel_size=3, padding=1, bias=False),
            nn.BatchNorm2d(out_ch),
            SqueezeExcite(out_ch),
        )
        self.skip = (
            nn.Identity()
            if in_ch == out_ch
            else nn.Sequential(
                nn.Conv2d(in_ch, out_ch, kernel_size=1, bias=False),
                nn.BatchNorm2d(out_ch),
            )
        )
        self.act = nn.SiLU(inplace=True)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.act(self.conv(x) + self.skip(x))


class SEResCRNN(nn.Module):
    """
    Full-resolution stem + Squeeze-and-Excitation Residual CNN + 2-layer BiGRU/BiLSTM + CTC head
    for 48x224 grayscale images (T = 56 sequence steps).
    """

    def __init__(
        self,
        num_classes: int,
        hidden_size: int = 192,
        dropout: float = 0.25,
        rnn_type: str = "gru",
    ):
        super().__init__()
        self.cnn = nn.Sequential(
            nn.Conv2d(1, 32, kernel_size=3, padding=1, bias=False),
            nn.BatchNorm2d(32),
            nn.SiLU(inplace=True),
            nn.MaxPool2d(2, 2),
            SEResidualBlock(32, 64),
            nn.MaxPool2d(2, 2),
            SEResidualBlock(64, 128),
            nn.MaxPool2d((2, 1), (2, 1)),
            SEResidualBlock(128, 192),
            nn.MaxPool2d((2, 1), (2, 1)),
            nn.Conv2d(192, 256, kernel_size=(3, 1), bias=False),
            nn.BatchNorm2d(256),
            nn.SiLU(inplace=True),
        )
        self.drop = nn.Dropout(dropout)
        rnn_cls = nn.LSTM if rnn_type == "lstm" else nn.GRU
        self.rnn = rnn_cls(
            input_size=256,
            hidden_size=hidden_size,
            num_layers=2,
            bidirectional=True,
            dropout=dropout,
        )
        self.norm = nn.LayerNorm(hidden_size * 2)
        self.head = nn.Linear(hidden_size * 2, num_classes)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = self.cnn(x).squeeze(2).permute(2, 0, 1)
        x = self.drop(x)
        seq, _ = self.rnn(x)
        seq = self.norm(seq)
        seq = self.drop(seq)
        logits = self.head(seq)
        return logits.log_softmax(dim=2)


class Hybrid64CRNN(nn.Module):
    """
    64x256 full-resolution stem + SE-Residual CNN + 2-layer BiGRU/BiLSTM +
    Positional Self-Attention Transformer + CTC head (T = 64 sequence steps).
    """

    def __init__(
        self,
        num_classes: int,
        hidden_size: int = 160,
        dropout: float = 0.25,
        rnn_type: str = "gru",
    ):
        super().__init__()
        self.cnn = nn.Sequential(
            nn.Conv2d(1, 24, kernel_size=3, padding=1, bias=False),
            nn.BatchNorm2d(24),
            nn.SiLU(inplace=True),
            nn.MaxPool2d(2, 2),
            SEResidualBlock(24, 48),
            nn.MaxPool2d(2, 2),
            SEResidualBlock(48, 96),
            nn.MaxPool2d((2, 1), (2, 1)),
            SEResidualBlock(96, 160),
            nn.MaxPool2d((2, 1), (2, 1)),
            nn.Conv2d(160, 224, kernel_size=(4, 1), bias=False),
            nn.BatchNorm2d(224),
            nn.SiLU(inplace=True),
        )
        d_model = hidden_size * 2
        self.drop = nn.Dropout(dropout)
        rnn_cls = nn.LSTM if rnn_type == "lstm" else nn.GRU
        self.rnn = rnn_cls(
            input_size=224,
            hidden_size=hidden_size,
            num_layers=2,
            bidirectional=True,
            dropout=dropout,
        )
        pe = torch.zeros(1, 128, d_model)
        pos = torch.arange(0, 128, dtype=torch.float).unsqueeze(1)
        div = torch.exp(torch.arange(0, d_model, 2).float() * (-math.log(10000.0) / d_model))
        pe[0, :, 0::2] = torch.sin(pos * div)
        pe[0, :, 1::2] = torch.cos(pos * div)
        self.register_buffer("pe", pe)

        enc = nn.TransformerEncoderLayer(
            d_model=d_model,
            nhead=4,
            dim_feedforward=512,
            dropout=0.2,
            activation="gelu",
            batch_first=True,
        )
        self.attn = nn.TransformerEncoder(enc, num_layers=1)
        self.norm = nn.LayerNorm(d_model)
        self.head = nn.Linear(d_model, num_classes)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = self.cnn(x).squeeze(2).permute(2, 0, 1)
        seq, _ = self.rnn(self.drop(x))
        seq_b = seq.permute(1, 0, 2)
        seq_b = seq_b + self.pe[:, : seq_b.size(1), :]
        seq_b = self.attn(seq_b)
        seq = self.norm(seq_b.permute(1, 0, 2))
        logits = self.head(self.drop(seq))
        return logits.log_softmax(dim=2)


def build_model(
    arch: str, num_classes: int, hidden_size: int, dropout: float
) -> nn.Module:
    if arch == "serescrnn":
        return SEResCRNN(
            num_classes=num_classes, hidden_size=hidden_size, dropout=dropout, rnn_type="gru"
        )
    if arch == "serescrnn_lstm":
        return SEResCRNN(
            num_classes=num_classes, hidden_size=hidden_size, dropout=dropout, rnn_type="lstm"
        )
    if arch == "hybrid64":
        return Hybrid64CRNN(
            num_classes=num_classes, hidden_size=hidden_size, dropout=dropout, rnn_type="gru"
        )
    if arch == "hybrid64_lstm":
        return Hybrid64CRNN(
            num_classes=num_classes, hidden_size=hidden_size, dropout=dropout, rnn_type="lstm"
        )
    return ResCRNN(num_classes=num_classes, hidden_size=hidden_size, dropout=dropout)


class ModelEMA:
    """Exponential Moving Average of model parameters and buffers."""

    def __init__(self, model: nn.Module, decay: float = 0.995):
        self.ema = copy.deepcopy(model).eval()
        self.decay = decay
        for p in self.ema.parameters():
            p.requires_grad_(False)

    @torch.no_grad()
    def update(self, model: nn.Module) -> None:
        msd = model.state_dict()
        for k, v in self.ema.state_dict().items():
            src = msd[k]
            if v.dtype.is_floating_point:
                v.mul_(self.decay).add_(src, alpha=1.0 - self.decay)
            else:
                v.copy_(src)
